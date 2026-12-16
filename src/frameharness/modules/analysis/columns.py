"""Actions that add, choose and change columns."""

from __future__ import annotations

import polars as pl

from frameharness.core import Action, ActionError, ActionResult, Param

from .expressions import sql_expression
from .rows import DATASET, INTO, apply

DTYPES = {"int64": pl.Int64, "uint64": pl.UInt64, "float64": pl.Float64, "string": pl.String, "boolean": pl.Boolean,
          "date": pl.Date, "datetime": pl.Datetime, "binary": pl.Binary, "categorical": pl.Categorical}
WINDOWS = ("cum_sum", "cum_count", "cum_min", "cum_max", "rolling_mean", "rolling_sum", "rolling_min",
           "rolling_max", "diff", "shift")
FILLS = ("value", "forward", "backward", "min", "max", "mean", "zero")


def select_columns(ctx, dataset, columns, into=None) -> ActionResult:
    return apply(ctx, dataset, into, "select_columns", {"columns": columns},
                 lambda lf: lf.select(columns), f"Selected {len(columns)} column(s)")


def rename_columns(ctx, dataset, renames, into=None) -> ActionResult:
    mapping = {r["from"]: r["to"] for r in renames}
    return apply(ctx, dataset, into, "rename_columns", {"renames": renames},
                 lambda lf: lf.rename(mapping), "Renamed columns")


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


def derive_column(ctx, dataset, name, expression, into=None) -> ActionResult:
    expr = sql_expression(expression).alias(name)
    return apply(ctx, dataset, into, "derive_column", {"name": name, "expression": expression},
                 lambda lf: lf.with_columns(expr), f"Added column {name}")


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
        cast_column, menu="Data"))
    api.add_action(Action(
        "derive_column", "Derive column", "Add a column computed by one SQL expression over the columns.",
        (DATASET, name, Param("expression", "str", "For example: length * 8, or UPPER(name)"), INTO),
        derive_column, menu="Data"))
    api.add_action(Action(
        "rank_column", "Rank", "Add the rank of each value of a column.",
        (DATASET, Param("column", "column", "Column to rank"), name,
         Param("method", "enum", "How equal values rank", required=False, default="ordinal",
               choices=("ordinal", "dense", "min", "max", "average")),
         Param("descending", "bool", "Rank the largest first", required=False, default=False), INTO),
        rank_column, menu="Data"))
    api.add_action(Action(
        "window", "Window and rolling", "Running totals, rolling statistics, differences and shifts.",
        (DATASET, Param("column", "column", "Column"),
         Param("function", "enum", "Function", choices=WINDOWS), name,
         Param("size", "int", "Window size for rolling_*, offset for shift and diff", required=False),
         Param("partition_by", "columns", "Compute separately for each of these", required=False),
         Param("order_by", "columns", "Order of the rows in the window", required=False), INTO),
        window, menu="Data"))
    api.add_action(Action(
        "fill_nulls", "Fill nulls", "Replace nulls in the columns.",
        (DATASET, Param("columns", "columns", "Columns"), Param("strategy", "enum", "What to use", choices=FILLS),
         Param("value", "scalar", "The value for the strategy 'value'", required=False), INTO),
        fill_nulls, menu="Data"))
