"""Actions that choose and order rows."""

from __future__ import annotations

import polars as pl

from frameharness.core import Action, ActionError, ActionResult, Param, Step

from .expressions import OPS, condition_expr, latin1

DATASET = Param("dataset", "dataset", "Dataset")
INTO = Param("into", "str", "Name of a new dataset for the result; omitted adds a step to this one", required=False)


def apply(ctx, dataset, into, action, arguments, function, message) -> ActionResult:
    """Add one step and report the dataset it produced."""
    result = ctx.workspace.apply(dataset, Step(action, arguments, function), into=into)
    return ActionResult(message, dataset=result.name)


def filter_rows(ctx, dataset, conditions, match="all", into=None) -> ActionResult:
    schema = ctx.workspace.get(dataset).schema()
    parts = [condition_expr(schema, c["column"], c["op"], c.get("value"), c.get("values")) for c in conditions]
    combined = pl.all_horizontal(parts) if match == "all" else pl.any_horizontal(parts)
    return apply(ctx, dataset, into, "filter_rows", {"conditions": conditions, "match": match},
                 lambda lf: lf.filter(combined), "Filtered rows")


def filter_value(ctx, dataset, column, value=None) -> ActionResult:
    """One quick filter: it takes the place of the previous quick filter instead of adding to it."""
    source = ctx.workspace.get(dataset)
    if source.steps and source.steps[-1].action == "filter_value":
        ctx.workspace.undo(dataset)
    schema = ctx.workspace.get(dataset).schema()
    condition = condition_expr(schema, column, "is_null" if value is None else "eq", value)
    return apply(ctx, dataset, None, "filter_value", {"column": column, "value": value},
                 lambda lf: lf.filter(condition), f"Showing one value of {column}")


def _search_expr(name: str, dtype: pl.DataType, text: str, mode: str) -> pl.Expr | None:
    if dtype.is_nested():
        return None
    if mode == "hex":
        if dtype not in (pl.Binary, pl.String):
            return None
        try:
            needle = bytes.fromhex(text.replace(" ", "").replace(":", ""))
        except ValueError:
            raise ActionError("In hex mode the text is hex digits, for example '27 01'") from None
        column = pl.col(name) if dtype == pl.Binary else pl.col(name).cast(pl.Binary)
        return column.bin.contains(needle)
    if dtype == pl.Binary:
        if mode == "text":
            return pl.col(name).bin.contains(text.encode())
        return latin1(name).str.contains(text)
    return pl.col(name).cast(pl.String).str.contains(text, literal=mode == "text")


def search(ctx, dataset, text, mode="text", columns=None, into=None) -> ActionResult:
    schema = ctx.workspace.get(dataset).schema()
    parts = [e for name in columns or schema if (e := _search_expr(name, schema[name], text, mode)) is not None]
    if not parts:
        raise ActionError("None of the columns can be searched this way")
    found = pl.any_horizontal([p.fill_null(False) for p in parts])
    return apply(ctx, dataset, into, "search", {"text": text, "mode": mode, "columns": columns},
                 lambda lf: lf.filter(found), "Searched")


def sort_rows(ctx, dataset, keys, replace_previous=False, into=None) -> ActionResult:
    steps = ctx.workspace.get(dataset).steps
    if replace_previous and not into and steps and steps[-1].action == "sort_rows":
        ctx.workspace.undo(dataset)
    by = [k["column"] for k in keys]
    descending = [k.get("descending", False) for k in keys]
    return apply(ctx, dataset, into, "sort_rows", {"keys": keys, "replace_previous": replace_previous},
                 lambda lf: lf.sort(by, descending=descending, nulls_last=True, maintain_order=True), "Sorted")


def deduplicate(ctx, dataset, columns=None, keep="first", into=None) -> ActionResult:
    return apply(ctx, dataset, into, "deduplicate", {"columns": columns, "keep": keep},
                 lambda lf: lf.unique(subset=columns, keep=keep, maintain_order=True), "Removed duplicate rows")


def drop_nulls(ctx, dataset, columns=None, into=None) -> ActionResult:
    return apply(ctx, dataset, into, "drop_nulls", {"columns": columns},
                 lambda lf: lf.drop_nulls(subset=columns), "Dropped rows with nulls")


def register(api) -> None:
    api.add_action(Action(
        "search", "Search", "Keep the rows where any of the columns contains the text.",
        (DATASET,
         Param("text", "str", "Text, regular expression, or hex bytes such as '27 01'"),
         Param("mode", "enum", "text: as written. regex: regular expression. hex: bytes, searched in binary and text "
               "columns", required=False, default="text", choices=("text", "regex", "hex")),
         Param("columns", "columns", "Columns to search; all when omitted", required=False),
         INTO),
        search, menu="Find"))
    api.add_action(Action(
        "sort_rows", "Sort rows", "Sort by one or more columns.",
        (DATASET, Param("keys", "objects", "Sort keys, the first one first", fields=(
            Param("column", "column", "Column"),
            Param("descending", "bool", "Largest first", required=False, default=False))),
         Param("replace_previous", "bool", "Take the place of a sort made just before", required=False, default=False),
         INTO),
        sort_rows, menu="Data"))
    api.add_action(Action(
        "deduplicate", "Remove duplicates", "Keep one row of each set of equal rows.",
        (DATASET, Param("columns", "columns", "Columns that make rows equal; all when omitted", required=False),
         Param("keep", "enum", "Which row to keep", required=False, default="first",
               choices=("first", "last", "none")), INTO),
        deduplicate, menu="Data"))
    api.add_action(Action(
        "drop_nulls", "Drop null rows", "Remove rows with a null in any of the columns.",
        (DATASET, Param("columns", "columns", "Columns to check; all when omitted", required=False), INTO),
        drop_nulls, menu="Data"))
    api.add_action(Action(
        "filter_value", "Quick filter", "Show the rows with one value in a column; replaces the previous quick filter.",
        (DATASET, Param("column", "column", "Column"),
         Param("value", "scalar", "The value; omitted shows the rows where it is null", required=False)),
        filter_value))
    api.add_action(Action(
        "filter_rows", "Filter rows", "Keep the rows that meet the conditions.",
        (DATASET,
         Param("conditions", "objects", "Conditions", fields=(
             Param("column", "column", "Column"),
             Param("op", "enum", "Operator", choices=OPS),
             Param("value", "scalar", "Value to compare with; binary columns take hex", required=False),
             Param("values", "scalars", "Values for 'in' and 'not_in'", required=False))),
         Param("match", "enum", "Rows must meet all or any condition", required=False, default="all",
               choices=("all", "any")),
         INTO),
        filter_rows, menu="Data"))
