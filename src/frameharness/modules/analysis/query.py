"""One action for what Polars expressions can say: new columns, a filter, group totals, sorting and a limit."""

from __future__ import annotations

from frameharness.core import Action, ActionError, ActionResult, Param

from .rows import apply
from .safe_expression import FUNCTIONS, expression

ANSWER_ROWS = 50


def query(ctx, dataset, columns=None, filter=None, group_by=None, aggregations=None, sort_by=None, descending=False,
          limit=None, answer_only=False, into=None) -> ActionResult:
    if not (columns or filter or group_by or aggregations or sort_by or limit):
        raise ActionError("Say what to do: columns, filter, group_by with aggregations, sort_by or limit")
    if group_by and not aggregations:
        raise ActionError("group_by needs aggregations")
    if limit is not None and limit < 1:
        raise ActionError("limit must be at least 1")
    added = [expression(c["expression"]).alias(c["name"]) for c in columns or []]
    condition = expression(filter) if filter else None
    totals = [expression(a["expression"]).alias(a["name"]) for a in aggregations or []]

    def run(lf):
        for column in added:  # one at a time, so that a column can use the one before
            lf = lf.with_columns(column)
        if condition is not None:
            lf = lf.filter(condition)
        if group_by:
            lf = lf.group_by(group_by, maintain_order=True).agg(totals)
        elif totals:
            lf = lf.select(totals)
        if sort_by:
            lf = lf.sort(sort_by, descending=descending, nulls_last=True, maintain_order=True)
        return lf.head(limit) if limit else lf

    # Errors from Polars are left as they are: they can quote cell values, which the chat then keeps from the model.
    result = run(ctx.workspace.get(dataset).lazy())
    result.collect_schema()
    if answer_only:
        rows = result.head(ANSWER_ROWS + 1).collect()
        cut = f", the first {ANSWER_ROWS} shown" if rows.height > ANSWER_ROWS else ""
        return ActionResult(f"{min(rows.height, ANSWER_ROWS)} row(s){cut}; nothing was changed",
                            values=rows.head(ANSWER_ROWS).to_dicts())
    arguments = {"columns": columns, "filter": filter, "group_by": group_by, "aggregations": aggregations,
                 "sort_by": sort_by, "descending": descending, "limit": limit}
    return apply(ctx, dataset, into, "query", arguments, run, "Ran the query")


def register(api, dataset: Param, into: Param) -> None:
    named = (Param("name", "str", "Name of the column"), Param("expression", "str", "Polars expression"))
    api.add_action(Action(
        "query", "Query",
        "Work on a dataset with Polars expressions, applied in this order: add columns, filter, group_by with "
        "aggregations, sort_by, limit. An expression is Polars as in Python, for example "
        "pl.col('a').str.count_matches('[A-Za-z]{3,}') or (pl.col('a') > 1) & pl.col('b').is_not_null(). "
        f"Available: pl.{{{', '.join(FUNCTIONS)}}}, expression methods with .str .bin .list .dt, and "
        "ascii(expression) for bytes as text (unprintable bytes are dots) and printable_count(expression) for the "
        "number of printable ASCII bytes. No lambdas or Python functions.",
        (dataset,
         Param("columns", "objects", "Columns to add or replace", required=False, fields=named),
         Param("filter", "str", "Keep the rows where this expression is true", required=False),
         Param("group_by", "strings", "Columns to group by, new ones included", required=False),
         Param("aggregations", "objects", "One result column each, for example pl.col('n').sum() or pl.len()",
               required=False, fields=named),
         Param("sort_by", "str", "Column of the result to sort by", required=False),
         Param("descending", "bool", "Largest first", required=False, default=False),
         Param("limit", "int", "Keep only the first rows", required=False),
         Param("answer_only", "bool", "Give you the result without creating or changing a dataset; use it to answer "
               "a question", required=False, default=False),
         into),
        query, menu="Data"))
