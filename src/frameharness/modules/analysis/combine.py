"""Join and concatenate datasets. The other datasets are taken as they are at the time of the step."""

from __future__ import annotations

import polars as pl

from frameharness.core import Action, ActionError, ActionResult, Param

from .rows import DATASET, INTO, apply

HOW = ("inner", "left", "full", "semi", "anti", "cross")


def join_datasets(ctx, dataset, other, how="inner", on=None, into=None) -> ActionResult:
    right = ctx.workspace.get(other).lazy()
    if how == "cross":
        keys = {}
    else:
        if not on:
            raise ActionError("Give the columns to join on")
        keys = {"left_on": [k["left"] for k in on], "right_on": [k["right"] for k in on]}
        if how == "full":
            keys["coalesce"] = True
    return apply(ctx, dataset, into, "join_datasets", {"other": other, "how": how, "on": on},
                 lambda lf: lf.join(right, how=how, maintain_order="left", **keys), f"Joined with {other}")


def concat_datasets(ctx, datasets, into, how="vertical") -> ActionResult:
    if into in ctx.workspace.names():
        raise ActionError(f"A dataset '{into}' already exists; choose a new name")
    frames = [ctx.workspace.get(name).lazy() for name in datasets]
    combined = pl.concat(frames, how="vertical_relaxed" if how == "vertical" else "diagonal_relaxed")
    combined.collect()  # mismatched columns fail here, before the dataset exists
    result = ctx.workspace.add(into, combined)
    return ActionResult(f"Concatenated {len(frames)} dataset(s) into {result.name}", dataset=result.name)


def register(api) -> None:
    api.add_action(Action(
        "join_datasets", "Join", "Join another dataset on matching columns.",
        (DATASET, Param("other", "dataset", "Dataset to join"),
         Param("how", "enum", "Kind of join", required=False, default="inner", choices=HOW),
         Param("on", "objects", "Pairs of columns that must match; not for cross", required=False, fields=(
             Param("left", "str", "Column of the dataset"), Param("right", "str", "Column of the other"))),
         INTO),
        join_datasets, menu="Data/Combine"))
    api.add_action(Action(
        "concat_datasets", "Concatenate", "Put the rows of several datasets one after another in a new dataset.",
        (Param("datasets", "strings", "Dataset names, in order"), Param("into", "str", "Name of the new dataset"),
         Param("how", "enum", "vertical: same columns. diagonal: all columns, nulls where missing", required=False,
               default="vertical", choices=("vertical", "diagonal"))),
        concat_datasets, menu="Data/Combine"))
