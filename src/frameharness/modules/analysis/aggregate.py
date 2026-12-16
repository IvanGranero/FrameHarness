"""Grouping, pivot and unpivot."""

from __future__ import annotations

import polars as pl

from frameharness.core import Action, ActionError, ActionResult, Param

from .rows import DATASET, INTO, apply

FUNCTIONS = ("count", "sum", "mean", "median", "min", "max", "first", "last", "n_unique", "std", "list")
PIVOTS = ("sum", "min", "max", "mean", "median", "first", "len")
MAX_PIVOT_COLUMNS = 200


def _aggregation(item) -> pl.Expr:
    function, column = item["function"], item.get("column")
    if column is None:
        if function != "count":
            raise ActionError(f"'{function}' needs a column")
        return pl.len().alias(item.get("name") or "count")
    col = pl.col(column)
    expr = {"count": col.count, "list": col.implode}.get(function, lambda: getattr(col, function)())()
    return expr.alias(item.get("name") or f"{column}_{function}")


def group_aggregate(ctx, dataset, by, aggregations, into=None) -> ActionResult:
    exprs = [_aggregation(a) for a in aggregations]
    return apply(ctx, dataset, into, "group_aggregate", {"by": by, "aggregations": aggregations},
                 lambda lf: lf.group_by(by, maintain_order=True).agg(exprs), "Grouped")


def pivot_table(ctx, dataset, on, index, values, function="first", into=None) -> ActionResult:
    found = (ctx.workspace.get(dataset).lazy().select(pl.col(on).unique(maintain_order=True))
             .head(MAX_PIVOT_COLUMNS + 1).collect().to_series())
    if found.len() > MAX_PIVOT_COLUMNS:
        raise ActionError(f"{on} has more than {MAX_PIVOT_COLUMNS} different values; filter or group first")
    return apply(ctx, dataset, into, "pivot_table",
                 {"on": on, "index": index, "values": values, "function": function},
                 lambda lf: lf.pivot(on, found, index=index, values=values, aggregate_function=function,
                                     maintain_order=True), "Pivoted")


def unpivot(ctx, dataset, on, index=None, into=None) -> ActionResult:
    return apply(ctx, dataset, into, "unpivot", {"on": on, "index": index},
                 lambda lf: lf.unpivot(on, index=index), "Unpivoted")


def register(api) -> None:
    api.add_action(Action(
        "group_aggregate", "Group and aggregate", "One row per group with the aggregated values.",
        (DATASET, Param("by", "columns", "Group by these columns"),
         Param("aggregations", "objects", "Values to compute", fields=(
             Param("function", "enum", "Function; count without a column counts rows", choices=FUNCTIONS),
             Param("column", "column", "Column", required=False),
             Param("name", "str", "Name of the result column", required=False))), INTO),
        group_aggregate, menu="Data", for_model=False))
    api.add_action(Action(
        "pivot_table", "Pivot", "Turn the values of one column into columns.",
        (DATASET, Param("on", "column", "Column whose values become columns"),
         Param("index", "columns", "Columns that identify a row"), Param("values", "column", "Column with the values"),
         Param("function", "enum", "How to combine several values", required=False, default="first", choices=PIVOTS),
         INTO),
        pivot_table, menu="Data", needs_cell_values=True))
    api.add_action(Action(
        "unpivot", "Unpivot", "Turn columns into rows of name and value.",
        (DATASET, Param("on", "columns", "Columns to turn into rows"),
         Param("index", "columns", "Columns to keep", required=False), INTO),
        unpivot, menu="Data"))
