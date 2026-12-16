"""Actions that choose and order rows."""

from __future__ import annotations

import polars as pl

from frameharness.core import Action, ActionResult, Param, Step

from .expressions import OPS, condition_expr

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


def register(api) -> None:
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
