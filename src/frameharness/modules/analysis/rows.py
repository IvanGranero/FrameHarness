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


def _conditions(schema: pl.Schema, conditions, match: str) -> pl.Expr:
    """``match`` joins the groups; inside a group the other way round applies, so "all" gives a and (b or c)."""
    together, inside = (pl.all_horizontal, pl.any_horizontal) if match == "all" else (pl.any_horizontal,
                                                                                    pl.all_horizontal)
    groups: dict = {}
    for index, c in enumerate(conditions):
        expr = condition_expr(schema, c["column"], c["op"], c.get("value"), c.get("values"))
        groups.setdefault(c.get("group") or index, []).append(expr)
    return together([parts[0] if len(parts) == 1 else inside(parts) for parts in groups.values()])


def filter_rows(ctx, dataset, conditions, match="all", count_only=False, into=None) -> ActionResult:
    source = ctx.workspace.get(dataset)
    combined = _conditions(source.schema(), conditions, match)
    if count_only:
        found = source.lazy().filter(combined).select(pl.len()).collect().item()
        return ActionResult(f"{found:,} row(s) meet the conditions; nothing was changed")
    return apply(ctx, dataset, into, "filter_rows", {"conditions": conditions, "match": match},
                 lambda lf: lf.filter(combined), "Filtered rows")


def filter_value(ctx, dataset, column, values=None, nulls=False, low=None, high=None) -> ActionResult:
    """The quick filter, on values or on a range: it takes the place of the previous one instead of adding to it."""
    ranged = low is not None or high is not None
    if not values and not nulls and not ranged:
        raise ActionError("Give the values or the range to show")
    source = ctx.workspace.get(dataset)
    if source.steps and source.steps[-1].action == "filter_value":
        ctx.workspace.undo(dataset)
    schema = ctx.workspace.get(dataset).schema()
    parts = [condition_expr(schema, column, "in", None, values)] if values else []
    if nulls:
        parts.append(condition_expr(schema, column, "is_null", None))
    bounds = [condition_expr(schema, column, op, value) for op, value in (("ge", low), ("le", high)) if value is not None]
    if bounds:
        parts.append(pl.all_horizontal(bounds))
    condition = pl.any_horizontal(parts)
    count = len(values or []) + nulls
    message = (f"Showing a range of {column}" if ranged else
               f"Showing one value of {column}" if count == 1 else f"Showing {count} values of {column}")
    arguments = {"column": column, "values": values, "nulls": nulls, "low": low, "high": high}
    return apply(ctx, dataset, None, "filter_value", arguments, lambda lf: lf.filter(condition), message)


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


def _text_conditions(schema: pl.Schema, names: list[str], text: str):
    """(the text as written ignoring case, or as bytes; how to say so; the same names as texts)."""
    binary = [n for n in names if schema[n] == pl.Binary]
    texts = [latin1(n) if n in binary else pl.col(n).cast(pl.String) for n in names]
    needle = text.encode().decode("latin-1").lower()
    parts = [expr.str.to_lowercase().str.contains(text.lower() if n not in binary else needle, literal=True)
             for n, expr in zip(names, texts)]
    how = "the text"
    raw = _hex_bytes(text)
    if raw is not None and binary:
        parts += [pl.col(n).bin.contains(raw) for n in binary]
        how = "the text or the bytes"
    return _any(parts), how, texts


def _search(schema: pl.Schema, names: list[str], text: str, lf: pl.LazyFrame,
            joined: list[pl.DataFrame]) -> tuple[pl.Expr, int, str, set[int]]:
    """(condition on a row, matching rows, how they matched, rows matched through a joined message). Only when the
    text as written finds nothing is it tried as a pattern. ``joined`` holds payloads split over several rows."""
    names = [n for n in names if not schema[n].is_nested()]
    if not names:
        raise ActionError("None of the columns can be searched")

    def find(condition: pl.Expr, joined_condition) -> tuple[pl.Expr, int, set[int]]:
        rows: set[int] = set()
        for frame in joined:
            rows.update(n for numbers in frame.filter(joined_condition)["rows"].to_list() for n in numbers)
        direct = lf.with_row_index("_row").filter(condition | pl.col("_row").is_in(list(rows)))
        return condition, direct.select(pl.len()).collect().item(), rows

    condition, how, texts = _text_conditions(schema, names, text)
    condition, found, rows = find(condition, _text_conditions(pl.Schema({"data": pl.Binary}), ["data"], text)[0])
    if not found and _is_pattern(text):
        pattern = _any([expr.str.contains(f"(?i){text}") for expr in texts])
        condition, found, rows = find(pattern, latin1("data").str.contains(f"(?i){text}"))
        how = "it as a pattern"
    return condition, found, how, rows


def search(ctx, dataset, text, columns=None, replace_previous=False, count_only=False, into=None) -> ActionResult:
    if not text:
        raise ActionError("Give something to search for")
    source = ctx.workspace.get(dataset)
    if replace_previous and not count_only and not into and source.steps and source.steps[-1].action == "search":
        ctx.workspace.undo(dataset)
    source = ctx.workspace.get(dataset)
    schema = source.schema()
    names = list(columns or schema)
    joined = []
    # A live dataset loses old rows, so row numbers found now would not stay true.
    if "data" in names and "data" in schema and not source.appendable:
        for join in ctx.contributions("search_join").values():
            frame = join(source.lazy())
            if frame is not None and frame.height:
                joined.append(frame)
    condition, found, how, rows = _search(schema, names, text, source.lazy(), joined)
    message = f"{found:,} row(s) match {how}" if found else "No rows match"
    if rows:
        message += f"; {len(rows):,} of them are frames of a long message that matched when put together"
    if count_only:
        return ActionResult(message + "; nothing was changed")
    numbers = list(rows)

    def keep(lf):
        if not numbers:
            return lf.filter(condition)
        return lf.with_row_index("_row").filter(condition | pl.col("_row").is_in(numbers)).drop("_row")

    return apply(ctx, dataset, into, "search",
                 {"text": text, "columns": columns, "replace_previous": replace_previous}, keep, message)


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
         Param("count_only", "bool", "Only say how many rows match; change nothing", required=False, default=False),
         INTO),
        search, menu="Find"))
    api.add_action(Action(
        "sort_rows", "Sort rows", "Sort by one or more columns.",
        (DATASET, Param("keys", "objects", "Sort keys, the first one first", fields=(
            Param("column", "column", "Column"),
            Param("descending", "bool", "Largest first", required=False, default=False))),
         Param("replace_previous", "bool", "Take the place of a sort made just before", required=False, default=False),
         INTO),
        sort_rows, menu="Data", for_model=False))
    api.add_action(Action(
        "deduplicate", "Remove duplicates", "Keep one row of each set of equal rows.",
        (DATASET, Param("columns", "columns", "Columns that make rows equal; all when omitted", required=False),
         Param("keep", "enum", "Which row to keep", required=False, default="first",
               choices=("first", "last", "none")), INTO),
        deduplicate, menu="Data"))
    api.add_action(Action(
        "drop_nulls", "Drop null rows", "Remove rows with a null in any of the columns.",
        (DATASET, Param("columns", "columns", "Columns to check; all when omitted", required=False), INTO),
        drop_nulls, menu="Data", for_model=False))
    api.add_action(Action(
        "filter_value", "Quick filter", "Show the rows with these values, or in this range, of a column; replaces the previous quick filter.",
        (DATASET, Param("column", "column", "Column"),
         Param("values", "scalars", "The values", required=False),
         Param("nulls", "bool", "Also the rows where it is null", required=False, default=False),
         Param("low", "scalar", "Range: the lowest value shown", required=False),
         Param("high", "scalar", "Range: the highest value shown", required=False)),
        filter_value, for_model=False))
    api.add_action(Action(
        "filter_rows", "Filter rows", "Keep the rows that meet the conditions.",
        (DATASET,
         Param("conditions", "objects", "Conditions", fields=(
             Param("column", "column", "Column"),
             Param("op", "enum", "Operator", choices=OPS),
             Param("value", "scalar", "Value to compare with; binary columns take hex", required=False),
             Param("values", "scalars", "Values for 'in' and 'not_in'", required=False),
             Param("group", "str", "Conditions with the same group name are combined the other way than match: with "
                   "match 'all' they are alternatives (or)", required=False))),
         Param("match", "enum", "Rows must meet all or any condition (or group)", required=False, default="all",
               choices=("all", "any")),
         Param("count_only", "bool", "Only say how many rows match; change nothing", required=False, default=False),
         INTO),
        filter_rows, menu="Data", for_model=False))
