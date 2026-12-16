"""DBC databases: open one as the table of its messages, or decode a CAN dataset into named signals."""

from pathlib import Path

import cantools
import polars as pl

from frameharness.core import Action, ActionError, ActionResult, Param, Reader

MAX_SIGNAL_ROWS = 2_000_000
MESSAGES = pl.Schema({"can_id": pl.UInt32, "extended": pl.Boolean, "message": pl.String, "length": pl.Int64,
                      "senders": pl.String, "signals": pl.String, "comment": pl.String})
SIGNALS = pl.Schema({"time": pl.Float64, "can_id": pl.UInt32, "message": pl.String, "senders": pl.String,
                     "signal": pl.String, "value": pl.Float64, "label": pl.String, "unit": pl.String})


def load(path: Path):
    try:
        return cantools.database.load_file(str(path), database_format="dbc", strict=False)
    except Exception as exc:  # noqa: BLE001 - the parser says where the file is wrong
        raise ActionError(f"Cannot read {path.name}: {str(exc)[:300]}") from None


def read(path: Path, options) -> pl.LazyFrame:
    rows = [(m.frame_id, m.is_extended_frame, m.name, m.length, ", ".join(m.senders),
             ", ".join(s.name for s in m.signals), m.comment or "") for m in load(path).messages]
    return pl.LazyFrame(rows, schema=MESSAGES, orient="row")


def decode_dbc(ctx, dataset, path, into=None) -> ActionResult:
    source = Path(path).expanduser()
    if not source.is_file():
        raise ActionError(f"There is no file {source}")
    messages = {(m.frame_id, m.is_extended_frame): m for m in load(source).messages}
    lazy = ctx.workspace.get(dataset).lazy()
    schema = lazy.collect_schema()
    missing = [c for c in ("can_id", "data") if c not in schema]
    if missing:
        raise ActionError(f"Not a CAN dataset: it has no column {', '.join(missing)}")
    frames = lazy.select(
        pl.col("time") if "time" in schema else pl.lit(None, pl.Float64).alias("time"), "can_id",
        pl.col("extended") if "extended" in schema else (pl.col("can_id") > 0x7FF).alias("extended"), "data").collect()
    rows, unknown, failed = [], 0, 0
    for index, (time, can_id, extended, data) in enumerate(frames.iter_rows()):
        if index % 10_000 == 0:
            ctx.progress(f"Decoding {index:,} frames", index, frames.height)
        message = messages.get((can_id, extended))
        if message is None:
            unknown += 1
            continue
        try:
            values = message.decode(data, decode_choices=True, allow_truncated=True)
        except Exception:  # noqa: BLE001 - a frame that does not fit its description
            failed += 1
            continue
        senders, units = ", ".join(message.senders), {s.name: s.unit for s in message.signals}
        for signal, value in values.items():
            label = None
            if hasattr(value, "name"):  # a named choice
                label, value = str(value.name), value.value
            if isinstance(value, (int, float)):
                rows.append((time, can_id, message.name, senders, signal, float(value), label, units.get(signal)))
        if len(rows) >= MAX_SIGNAL_ROWS:
            raise ActionError(f"More than {MAX_SIGNAL_ROWS:,} signal values; filter the frames first")
    ctx.progress("")
    result = ctx.workspace.add(into or f"{dataset}_signals", pl.LazyFrame(rows, schema=SIGNALS, orient="row"))
    notes = [f"{unknown:,} frames are not in the database"] * bool(unknown)
    notes += [f"{failed:,} frames could not be decoded"] * bool(failed)
    return ActionResult("; ".join([f"Decoded {len(rows):,} signal values into {result.name}", *notes]),
                        dataset=result.name)


def register(api) -> None:
    api.add_reader(Reader("dbc", (".dbc",), read, "DBC databases"))
    api.add_action(Action(
        "decode_dbc", "Decode with DBC",
        "Decode CAN frames with a DBC file into one row per signal value, with the message name and sending module.",
        (Param("dataset", "dataset", "CAN dataset"), Param("path", "path", "DBC file"),
         Param("into", "str", "Name of the new dataset", required=False)),
        decode_dbc, effects=frozenset({"read", "network"}), menu="Data"))  # the file's names can reach the model
    api.add_group("dbc", "with a DBC file, turn CAN frames into named signals and see which module sends them", ("decode_dbc",),
                  columns=("can_id",))
    api.add_prompt("A CAN identifier alone does not say which module sent it. Say so unless a DBC file, a list from "
                   "the user or the traffic itself shows it, and name that evidence. open_file on a .dbc gives its "
                   "messages with their senders.")
