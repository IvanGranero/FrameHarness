"""Actions on the workspace itself. Everything else is a module."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import polars as pl

from . import script
from .actions import Action, ActionResult, Param
from .errors import ActionError

DATASET = Param("dataset", "dataset", "Dataset name")


def _list(ctx) -> ActionResult:
    rows = []
    for name in ctx.workspace.names():
        dataset = ctx.workspace.get(name)
        rows.append({"dataset": name, "rows": dataset.row_count(), "columns": len(dataset.schema()),
                     "steps": len(dataset.steps)})
    return ActionResult(f"{len(rows)} dataset(s)", values=rows)


def _describe(ctx, dataset) -> ActionResult:
    lazy = ctx.workspace.get(dataset).lazy()
    schema = lazy.collect_schema()
    table = {"column": list(schema), "dtype": [str(t) for t in schema.values()]}
    frame = lazy.select(
        *[pl.col(c).null_count().alias(f"n{i}") for i, c in enumerate(schema)],
        *[pl.col(c).n_unique().alias(f"u{i}") for i, c in enumerate(schema)],
        *[(pl.col(c).min() if t.is_numeric() or t.is_temporal() or t == pl.String else pl.lit(None)).cast(pl.String)
          .alias(f"a{i}") for i, (c, t) in enumerate(schema.items())],
        *[(pl.col(c).max() if t.is_numeric() or t.is_temporal() or t == pl.String else pl.lit(None)).cast(pl.String)
          .alias(f"z{i}") for i, (c, t) in enumerate(schema.items())],
    ).collect().row(0, named=True)
    for key, prefix in (("nulls", "n"), ("unique", "u"), ("min", "a"), ("max", "z")):
        table[key] = [frame[f"{prefix}{i}"] for i in range(len(schema))]
    values = [dict(zip(table, row)) for row in zip(*table.values())]
    return ActionResult(f"Summary of {dataset}", dataset=dataset, values=values)


def _value_counts(ctx, dataset, column, limit) -> ActionResult:
    lazy = ctx.workspace.get(dataset).lazy()
    count = "count" if column != "count" else "rows"
    counts = (lazy.group_by(column).agg(pl.len().alias(count))
              .sort([count, column], descending=[True, False]).head(max(1, limit) + 1).collect())
    more = counts.height > limit
    message = f"{min(counts.height, limit)} values of {column}" + (" (more exist)" if more else "")
    return ActionResult(message, values=counts.head(limit).to_dicts())


def _rename(ctx, dataset, new_name) -> ActionResult:
    ctx.workspace.rename(dataset, new_name)
    return ActionResult(f"Renamed {dataset} to {new_name}", dataset=new_name)


def _remove(ctx, dataset) -> ActionResult:
    ctx.workspace.remove(dataset)
    return ActionResult(f"Removed {dataset}")


def _undo(ctx, dataset) -> ActionResult:
    ctx.workspace.undo(dataset)
    return ActionResult(f"Undid the last step of {dataset}", dataset=dataset)


def _redo(ctx, dataset) -> ActionResult:
    ctx.workspace.redo(dataset)
    return ActionResult(f"Redid a step of {dataset}", dataset=dataset)


def register(api, app: Any) -> None:
    def export_script(ctx, path, overwrite=False) -> ActionResult:
        target = Path(path).expanduser()
        if target.exists() and not overwrite:
            raise ActionError(f"{target} exists; pass overwrite=true to replace it")
        streamed = [n for n in app.workspace.names() if app.workspace.get(n).appendable]
        target.write_text(script.render(app.log, streamed), encoding="utf-8")
        return ActionResult(f"Wrote the history script to {target}")

    actions = [
        Action("list_datasets", "List datasets", "List the loaded datasets with their size.", (), _list,
               for_model=False),  # every request to the model starts with this
        Action("describe_dataset", "Describe", "Column types, null and unique counts, minimum and maximum.",
               (DATASET,), _describe, menu="Data"),
        Action("value_counts", "Count values", "The most frequent values of a column with their counts.",
               (DATASET, Param("column", "column", "Column to count"),
                Param("limit", "int", "Most values to return", required=False, default=100)),
               _value_counts, menu="Data"),
        Action("rename_dataset", "Rename dataset", "Give a dataset a new name.",
               (DATASET, Param("new_name", "str", "New name")), _rename, menu="Dataset"),
        Action("remove_dataset", "Remove dataset", "Remove a dataset from the workspace.", (DATASET,), _remove,
               effects=frozenset({"destructive"}), menu="Dataset"),
        Action("undo", "Undo", "Undo the last step of a dataset.", (DATASET,), _undo, menu="Dataset"),
        Action("redo", "Redo", "Redo the step undone last.", (DATASET,), _redo, menu="Dataset"),
        Action("export_script", "Save steps as Python script", "Write the steps that changed the data as a Python script that "
               "repeats them.",
               (Param("path", "path", "File to write"),
                Param("overwrite", "bool", "Replace an existing file", required=False, default=False)),
               export_script, effects=frozenset({"write"}), menu="File"),
    ]
    for action in actions:
        api.add_action(action)
    api.add_group("manage", "rename or remove a dataset, redo, save data, a script or a chart to a file",
                  ("rename_dataset", "remove_dataset", "redo", "export_script"))
