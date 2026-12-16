"""Example: one action. It becomes a chat tool, a menu entry with a form, and a script call."""

import polars as pl

from frameharness.core import Action, ActionResult, Param, Step


def add_length(ctx, dataset, column, into=None) -> ActionResult:
    step = Step("add_length", {"column": column},
                lambda lf: lf.with_columns(pl.col(column).cast(pl.String).str.len_chars().alias(f"{column}_len")))
    result = ctx.workspace.apply(dataset, step, into=into)  # one undoable step, never a change in place
    return ActionResult(f"Added {column}_len", dataset=result.name)


def register(api) -> None:
    api.add_action(Action(
        "add_length", "Add text length", "Add a column with the length of a text column.",
        (Param("dataset", "dataset", "Dataset"), Param("column", "column", "Text column"),
         Param("into", "str", "New dataset name", required=False)),
        add_length, menu="Data"))
