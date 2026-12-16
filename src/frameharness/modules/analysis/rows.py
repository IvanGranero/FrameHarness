"""Actions that choose and order rows."""

from __future__ import annotations

import re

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


def _hex_bytes(text: str) -> bytes | None:
    """``text`` as bytes when it is written like bytes: '27 01', '27:01' or '0x2701'."""
    digits = re.sub(r"[\s:]", "", text.strip().removeprefix("0x"))
    return bytes.fromhex(digits) if re.fullmatch(r"(?:[0-9a-fA-F]{2})+", digits) else None


def _is_pattern(text: str) -> bool:
    if not re.search(r"[\\^$.|?*+()\[\]{}]", text):
        return False
    try:
        pl.Series([""]).str.contains(text)
    except pl.exceptions.ComputeError:
        return False
    return True


def _any(parts: list[pl.Expr]) -> pl.Expr:
    return pl.any_horizontal([part.fill_null(False) for part in parts])


def _search(schema: pl.Schema, names: list[str], text: str, lf: pl.LazyFrame) -> tuple[pl.Expr, int, str]:
    """(condition, matching rows, how they matched). The text is looked for as written, ignoring case, and as bytes
    in binary columns; only when that finds nothing is it tried as a pattern."""
    names = [n for n in names if not schema[n].is_nested()]
    if not names:
        raise ActionError("None of the columns can be searched")
    binary = [n for n in names if schema[n] == pl.Binary]
    texts = [latin1(n) if n in binary else pl.col(n).cast(pl.String) for n in names]

    def count(condition: pl.Expr) -> int:
        return lf.filter(condition).select(pl.len()).collect().item()

    needle = text.encode().decode("latin-1").lower()
    parts = [expr.str.to_lowercase().str.contains(text.lower() if n not in binary else needle, literal=True)
             for n, expr in zip(names, texts)]
    how = "the text"
    raw = _hex_bytes(text)
    if raw is not None and binary:
        parts += [pl.col(n).bin.contains(raw) for n in binary]
        how = "the text or the bytes"
    condition = _any(parts)
    found = count(condition)
    if not found and _is_pattern(text):
        condition = _any([expr.str.contains(f"(?i){text}") for expr in texts])
        found, how = count(condition), "it as a pattern"
    return condition, found, how


def search(ctx, dataset, text, columns=None, replace_previous=False, into=None) -> ActionResult:
    if not text:
        raise ActionError("Give something to search for")
    source = ctx.workspace.get(dataset)
    if replace_previous and not into and source.steps and source.steps[-1].action == "search":
        ctx.workspace.undo(dataset)
    source = ctx.workspace.get(dataset)
    schema = source.schema()
    condition, found, how = _search(schema, list(columns or schema), text, source.lazy())
    message = f"{found:,} row(s) match {how}" if found else "No rows match"
    return apply(ctx, dataset, into, "search",
                 {"text": text, "columns": columns, "replace_previous": replace_previous},
                 lambda lf: lf.filter(condition), message)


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
        "search", "Search", "Keep the rows that contain something. Give it as you would say it: words, part of a "
        "value, bytes such as '27 01', or a pattern. How to match is worked out from the text.",
        (DATASET,
         Param("text", "str", "What to look for"),
         Param("columns", "columns", "Columns to search; all when omitted", required=False),
         Param("replace_previous", "bool", "Take the place of a search made just before", required=False,
               default=False),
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
        filter_value, for_model=False))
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
