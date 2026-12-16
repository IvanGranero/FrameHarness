"""Open and export tables. Other modules add formats by registering readers and writers."""

from __future__ import annotations

import os
import uuid
from pathlib import Path

import polars as pl

from frameharness.core import Action, ActionError, ActionResult, Param

from .readers import READERS
from .writers import WRITERS


def _pick(table, path: Path, format: str | None, kind: str):
    if format:
        if format not in table:
            raise ActionError(f"Unknown format '{format}'. {kind}: {', '.join(table)}")
        return table[format]
    name = path.name.lower()
    matches = [(len(ext), item) for item in table.values() for ext in item.extensions if name.endswith(ext)]
    if not matches:
        raise ActionError(f"No {kind.lower()} for '{path.name}'; pass format. {kind}: {', '.join(table)}")
    return max(matches, key=lambda m: m[0])[1]


def open_file(ctx, path, format=None, name=None) -> ActionResult:
    source = Path(path).expanduser()
    if not source.is_file():
        raise ActionError(f"There is no file {source}")
    reader = _pick(ctx.readers, source, format, "Readers")
    ctx.progress(f"Reading {source.name}")
    notes: list[str] = []  # a reader's remarks, for example about lines it skipped; never cell values
    frame = reader.read(source, {"progress": ctx.progress, "note": notes.append})
    frame.select(pl.len()).collect()  # a file that cannot be read is not added
    for adjust in ctx.contributions("on_open").values():  # a module that knows this kind of table can type it
        adjusted = adjust(frame)
        if adjusted is not None:
            frame, note = adjusted
            notes.append(note)
    dataset = ctx.workspace.add(name or source.name.split(".")[0], frame)
    ctx.progress("")
    message = "; ".join([f"Opened {source.name} as {dataset.name}", *notes])
    return ActionResult(message, dataset=dataset.name)


def export_file(ctx, dataset, path, format=None, overwrite=False) -> ActionResult:
    target = Path(path).expanduser()
    writer = _pick(ctx.writers, target, format, "Writers")
    if target.exists() and not overwrite:
        raise ActionError(f"{target} exists; pass overwrite=true to replace it")
    frame = ctx.workspace.get(dataset).lazy()
    ctx.progress(f"Writing {target.name}")
    # Written beside the target first: the dataset may be reading the very file that is replaced.
    partial = target.with_name(f".{uuid.uuid4().hex}-{target.name}")
    try:
        writer.write(frame, partial)
        ctx.check_cancelled()
        os.replace(partial, target)
    finally:
        partial.unlink(missing_ok=True)
    ctx.progress("")
    return ActionResult(f"Wrote {dataset} to {target}")


def register(api) -> None:
    for reader in READERS:
        api.add_reader(reader)
    for writer in WRITERS:
        api.add_writer(writer)
    fmt = Param("format", "str", "Format name; guessed from the extension when omitted", required=False)
    api.add_action(Action(
        "open_file", "Open file", "Load a file as a new dataset.",
        (Param("path", "path", "File to open"), fmt,
         Param("name", "str", "Dataset name; taken from the file name when omitted", required=False)),
        open_file, effects=frozenset({"read", "network"}),  # its contents can reach the model
        menu="File"))
    api.add_action(Action(
        "export_file", "Export dataset", "Write a dataset to a file.",
        (Param("dataset", "dataset", "Dataset"), Param("path", "path", "File to write"), fmt,
         Param("overwrite", "bool", "Replace an existing file", required=False, default=False)),
        export_file, effects=frozenset({"write"}), menu="File"))
    api.add_group("manage", "rename or remove a dataset, redo, save data, a script or a chart to a file",
                  ("export_file",))
