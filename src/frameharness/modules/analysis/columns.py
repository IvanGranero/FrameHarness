"""Actions that add, choose and change columns."""

from __future__ import annotations

import polars as pl

from frameharness.core import Action, ActionError, ActionResult, Param, ascii_text

from .expressions import literal
from .rows import DATASET, INTO, apply

DTYPES = {"int64": pl.Int64, "uint64": pl.UInt64, "float64": pl.Float64, "string": pl.String, "boolean": pl.Boolean,
          "date": pl.Date, "datetime": pl.Datetime, "binary": pl.Binary, "categorical": pl.Categorical}
WINDOWS = ("cum_sum", "cum_count", "cum_min", "cum_max", "rolling_mean", "rolling_sum", "rolling_min",
           "rolling_max", "diff", "shift")
PAIRS = ("add", "subtract", "multiply", "divide", "remainder", "join_text")  # with a second column or a value
SINGLES = ("uppercase", "lowercase", "text_length", "absolute", "round")
FILLS = ("value", "forward", "backward", "min", "max", "mean", "zero")


def select_columns(ctx, dataset, columns, into=None) -> ActionResult:
    return apply(ctx, dataset, into, "select_columns", {"columns": columns},
                 lambda lf: lf.select(columns), f"Selected {len(columns)} column(s)")


def rename_columns(ctx, dataset, renames, into=None) -> ActionResult:
    mapping = {r["from"]: r["to"] for r in renames}
    return apply(ctx, dataset, into, "rename_columns", {"renames": renames},
                 lambda lf: lf.rename(mapping), "Renamed columns")


def add_ascii_column(ctx, dataset, column, name=None, into=None) -> ActionResult:
    schema = ctx.workspace.get(dataset).schema()
    if schema[column] != pl.Binary:
        raise ActionError(f"{column} does not hold bytes; for hex text, cast it to binary_from_hex first")
    name = name or ("ascii" if column == "data" else f"{column}_ascii")
    if name in schema:
        raise ActionError(f"There is already a column {name}")
    text = pl.col(column).map_batches(
        lambda s: pl.Series(s.name, [None if v is None else ascii_text(v) for v in s], dtype=pl.String),
        return_dtype=pl.String).alias(name)
    return apply(ctx, dataset, into, "add_ascii_column", {"column": column, "name": name},
                 lambda lf: lf.with_columns(text), f"Added {name}: {column} as ASCII, unprintable bytes as dots")


def cast_column(ctx, dataset, column, dtype, into=None) -> ActionResult:
    source = ctx.workspace.get(dataset).lazy()
    current = source.collect_schema()[column]
    text = current == pl.String
    if dtype == "binary_from_hex":
        if not text:
            raise ActionError("binary_from_hex needs a text column")
        converted = pl.col(column).str.replace_all(r"[\s:]", "").str.decode("hex", strict=False)
    elif dtype == "datetime" and text:
        converted = pl.col(column).str.to_datetime(strict=False)
    elif dtype == "date" and text:
        converted = pl.col(column).str.to_date(strict=False)
    else:
        converted = pl.col(column).cast(DTYPES[dtype], strict=False)
    before, after = source.select(pl.col(column).null_count(), converted.null_count().alias("_after")).collect().row(0)
    lost = after - before
    message = f"Cast {column} to {dtype}" + (f"; {lost} value(s) could not be converted and are null" if lost else "")
    return apply(ctx, dataset, into, "cast_column", {"column": column, "dtype": dtype},
                 lambda lf: lf.with_columns(converted), message)


def derive_column(ctx, dataset, name, column, operation, other_column=None, value=None, into=None) -> ActionResult:
    schema = ctx.workspace.get(dataset).schema()
    col = pl.col(column)
    if operation in PAIRS:
        if (other_column is None) == (value is None):
            raise ActionError(f"'{operation}' needs either other_column or value")
        if operation == "join_text":
            other = pl.col(other_column).cast(pl.String) if other_column else pl.lit(str(value))
            expr = col.cast(pl.String) + other
        else:
            if other_column:
                other = pl.col(other_column)
            else:
                dtype = schema[column]
                other = literal(value, pl.Float64 if "." in str(value) else dtype)
            method = {"add": "add", "subtract": "sub", "multiply": "mul", "divide": "truediv", "remainder": "mod"}
            expr = getattr(col, method[operation])(other)
    elif operation == "text_length":
        expr = col.cast(pl.String).str.len_chars()
    elif operation in ("uppercase", "lowercase"):
        expr = getattr(col.cast(pl.String).str, f"to_{operation}")()
    else:
        expr = col.abs() if operation == "absolute" else col.round()
    expr = expr.alias(name)
    arguments = {"name": name, "column": column, "operation": operation, "other_column": other_column, "value": value}
    return apply(ctx, dataset, into, "derive_column", arguments, lambda lf: lf.with_columns(expr),
                 f"Added column {name}")


def rank_column(ctx, dataset, column, name, method="ordinal", descending=False, into=None) -> ActionResult:
    expr = pl.col(column).rank(method=method, descending=descending).alias(name)
    return apply(ctx, dataset, into, "rank_column",
                 {"column": column, "name": name, "method": method, "descending": descending},
                 lambda lf: lf.with_columns(expr), f"Added rank column {name}")


def window(ctx, dataset, column, function, name, size=None, partition_by=None, order_by=None,
           into=None) -> ActionResult:
    col = pl.col(column)
    if function.startswith("rolling_"):
        if not size or size < 1:
            raise ActionError("Rolling functions need size, the number of rows in the window")
        expr = getattr(col, function)(window_size=size)
    elif function in ("shift", "diff"):
        expr = getattr(col, function)(1 if size is None else size)
    else:
        expr = getattr(col, function)()
    if partition_by or order_by:
        expr = expr.over(partition_by or pl.lit(0), order_by=order_by or None)
    expr = expr.alias(name)
    arguments = {"column": column, "function": function, "name": name, "size": size, "partition_by": partition_by,
                 "order_by": order_by}
    return apply(ctx, dataset, into, "window", arguments, lambda lf: lf.with_columns(expr), f"Added column {name}")


def fill_nulls(ctx, dataset, columns, strategy, value=None, into=None) -> ActionResult:
    schema = ctx.workspace.get(dataset).schema()
    fills = []
    for column in columns:
        col = pl.col(column)
        if strategy == "value":
            if value is None:
                raise ActionError("The strategy 'value' needs a value")
            text = schema[column] == pl.String
            fills.append(col.fill_null(pl.lit(str(value)) if text else pl.lit(value).cast(schema[column])))
        else:
            fills.append(col.fill_null(strategy=strategy))
    return apply(ctx, dataset, into, "fill_nulls", {"columns": columns, "strategy": strategy, "value": value},
                 lambda lf: lf.with_columns(fills), "Filled nulls")


def register(api) -> None:
    name = Param("name", "str", "Name of the new column")
    api.add_action(Action(
        "select_columns", "Select columns", "Keep only these columns, in this order.",
        (DATASET, Param("columns", "columns", "Columns to keep"), INTO), select_columns, menu="Data"))
    api.add_action(Action(
        "rename_columns", "Rename columns", "Rename columns.",
        (DATASET, Param("renames", "objects", "Old and new names", fields=(
            Param("from", "column", "Current name"), Param("to", "str", "New name"))), INTO),
        rename_columns, menu="Data"))
    api.add_action(Action(
        "cast_column", "Change column type", "Convert a column; values that cannot be converted become null.",
        (DATASET, Param("column", "column", "Column"),
         Param("dtype", "enum", "New type", choices=(*DTYPES, "binary_from_hex")), INTO),
        cast_column, menu="Data", for_model=False))
    api.add_action(Action(
        "add_ascii_column", "Add ASCII column", "Add a column showing a bytes column as ASCII text, one character per "
        "byte, with a dot for each unprintable byte.",
        (DATASET, Param("column", "column", "Bytes column"),
         Param("name", "str", "Name of the new column", required=False), INTO),
        add_ascii_column, menu="Data", for_model=False))
    api.add_action(Action(
        "derive_column", "Derive column", "Add a column computed from a column and, for arithmetic or joining text, "
        "a second column or a value.",
        (DATASET, name, Param("column", "column", "Column"),
         Param("operation", "enum", "What to compute", choices=(*PAIRS, *SINGLES)),
         Param("other_column", "column", "Second column", required=False),
         Param("value", "scalar", "Or a fixed value", required=False), INTO),
        derive_column, menu="Data", for_model=False))
    api.add_action(Action(
        "rank_column", "Rank", "Add the rank of each value of a column.",
        (DATASET, Param("column", "column", "Column to rank"), name,
         Param("method", "enum", "How equal values rank", required=False, default="ordinal",
               choices=("ordinal", "dense", "min", "max", "average")),
         Param("descending", "bool", "Rank the largest first", required=False, default=False), INTO),
        rank_column, menu="Data", for_model=False))
    api.add_action(Action(
        "window", "Window and rolling", "Running totals, rolling statistics, differences and shifts.",
        (DATASET, Param("column", "column", "Column"),
         Param("function", "enum", "Function", choices=WINDOWS), name,
         Param("size", "int", "Window size for rolling_*, offset for shift and diff", required=False),
         Param("partition_by", "columns", "Compute separately for each of these", required=False),
         Param("order_by", "columns", "Order of the rows in the window", required=False), INTO),
        window, menu="Data", for_model=False))
    api.add_action(Action(
        "fill_nulls", "Fill nulls", "Replace nulls in the columns.",
        (DATASET, Param("columns", "columns", "Columns"), Param("strategy", "enum", "What to use", choices=FILLS),
         Param("value", "scalar", "The value for the strategy 'value'", required=False), INTO),
        fill_nulls, menu="Data", for_model=False))
