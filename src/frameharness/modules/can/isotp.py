"""ISO-TP (ISO 15765-2) reassembly: the pieces of a long message, spread over CAN frames, joined back together.

Normal addressing only. Flow control frames carry no data. A message whose pieces do not arrive in order and within
``TIMEOUT_S`` of each other is left out and counted."""

from __future__ import annotations

import polars as pl

from frameharness.core import ActionError, ActionResult

TIMEOUT_S = 1.0
SCHEMA = pl.Schema({"time": pl.Float64, "end_time": pl.Float64, "interface": pl.String, "identifier": pl.String,
                    "can_id": pl.UInt32, "extended": pl.Boolean, "protocol": pl.String, "frames": pl.UInt32,
                    "length": pl.UInt32, "data": pl.Binary})


def _diagnostic(can_id: int, extended: bool) -> bool:
    """The identifiers set aside for diagnostics (ISO 15765-4)."""
    return (can_id >> 16) in (0x18DA, 0x18DB) if extended else 0x7DF <= can_id <= 0x7EF


def _single(data: bytes) -> bytes | None:
    length, start = data[0] & 0x0F, 1
    if not length and len(data) > 8:  # CAN FD: the length is in the next byte
        length, start = data[1], 2
    elif length > 7:
        return None
    return data[start:start + length] if 0 < length <= len(data) - start else None


def _first(data: bytes) -> tuple[int, bytes] | None:
    """(whole length, the bytes carried) of a first frame."""
    if len(data) < 8:
        return None
    length, start = ((data[0] & 0x0F) << 8) | data[1], 2
    if not length:  # more than 4095 bytes
        length, start = int.from_bytes(data[2:6], "big"), 6
    return (length, data[start:]) if length > len(data) - start else None


def reassemble(frames, check=lambda index: None):
    """(messages, incomplete, identifiers that used more than one frame) from (time, interface, can_id, extended, data)
    rows in the order received. A message is (start, end, interface, can_id, extended, frame numbers, data)."""
    pending: dict[tuple, dict] = {}
    messages, segmented, incomplete = [], set(), 0
    for index, (time, interface, can_id, extended, data) in enumerate(frames):
        check(index)
        if not data:
            continue
        key, kind = (interface, can_id, extended), data[0] >> 4
        if kind == 0:
            payload = _single(data)
            if payload is not None:
                incomplete += pending.pop(key, None) is not None
                messages.append((index, (time, time, interface, can_id, extended, [index], payload)))
        elif kind == 1:
            first = _first(data)
            if first is not None:
                incomplete += key in pending
                pending[key] = {"at": index, "start": time, "last": time, "length": first[0],
                                "data": bytearray(first[1]), "next": 1, "frames": [index]}
        elif kind == 2 and key in pending:
            state = pending[key]
            late = time is not None and state["last"] is not None and time - state["last"] > TIMEOUT_S
            if late or data[0] & 0x0F != state["next"]:
                del pending[key]
                incomplete += 1
                continue
            state["data"] += data[1:]
            state["frames"].append(index)
            state.update(last=time, next=(state["next"] + 1) % 16)
            if len(state["data"]) >= state["length"]:
                del pending[key]
                segmented.add(key)
                messages.append((state["at"], (state["start"], time, interface, can_id, extended, state["frames"],
                                               bytes(state["data"][:state["length"]]))))
    messages.sort(key=lambda m: m[0])  # in the order the messages started
    return [m for _, m in messages], incomplete + len(pending), segmented


def _frames(lf: pl.LazyFrame, *, row_numbers: bool = False) -> pl.DataFrame:
    """The CAN frames of a CAN log or monitor dataset, or of a packet capture. ``row_numbers`` adds, last, the row of
    each frame in ``lf``."""
    if row_numbers:
        lf = lf.with_row_index("_row")
    schema = lf.collect_schema()
    if "data" in schema and "can_id" not in schema and {"identifier", "protocol"} <= set(schema):
        lf = lf.filter(pl.col("protocol").str.starts_with("CAN")).with_columns(
            pl.col("identifier").str.strip_prefix("0x").str.to_integer(base=16, strict=False).alias("can_id"))
        schema = lf.collect_schema()
    if "can_id" not in schema or "data" not in schema:
        raise ActionError("Not CAN frames: the dataset needs the columns can_id and data")
    if schema["data"] != pl.Binary:
        raise ActionError("data must hold bytes, not text: cast it to binary_from_hex first")
    defaults = {"time": pl.lit(None, pl.Float64), "interface": pl.lit(""), "extended": pl.col("can_id") > 0x7FF}
    columns = [pl.col(n) if n in schema else defaults[n].alias(n) for n in defaults]
    return lf.select(*columns[:2], "can_id", columns[2], "data", *(["_row"] if row_numbers else [])).collect()


def data_from_hex(lf: pl.LazyFrame):
    """For opening a file: CAN frames whose data was saved as hex text get it back as bytes, if every value is hex.
    Returns (frames, what was done) or None."""
    schema = lf.collect_schema()
    if schema.get("data") != pl.String:
        return None
    if "can_id" not in schema:
        if not {"identifier", "protocol"} <= set(schema) or not lf.filter(
                pl.col("protocol").cast(pl.String).str.starts_with("CAN")).head(1).collect().height:
            return None
    data = pl.col("data").str.replace_all(r"[\s:]", "").str.decode("hex", strict=False)
    if lf.select((data.is_null() & pl.col("data").is_not_null()).any()).collect().item():
        return None
    return lf.with_columns(data), "data was hex text and was read as bytes"


def joined_payloads(lf: pl.LazyFrame) -> pl.DataFrame | None:
    """For search: the payload of every message that was split, and the rows of ``lf`` that carried it."""
    schema = lf.collect_schema()
    if schema.get("data") != pl.Binary or not ("can_id" in schema and schema["can_id"].is_integer()
                                               or {"identifier", "protocol"} <= set(schema)):
        return None
    if "protocol" in schema and lf.filter(pl.col("protocol") == "ISOTP").head(1).collect().height:
        return None  # already put together
    frames = _frames(lf, row_numbers=True)
    numbers = frames["_row"].to_list()
    messages, _, _ = reassemble(frames.drop("_row").iter_rows())
    split = [(m[6], [numbers[i] for i in m[5]]) for m in messages if len(m[5]) > 1]
    return pl.DataFrame(split, schema={"data": pl.Binary, "rows": pl.List(pl.UInt32)}, orient="row")


def reassemble_isotp(ctx, dataset, ids=None, into=None) -> ActionResult:
    try:
        wanted = {int(text, 16) for text in ids or []}
    except ValueError:
        raise ActionError("ids are hexadecimal CAN identifiers, for example 0x7E8") from None
    frames = _frames(ctx.workspace.get(dataset).lazy())
    if wanted:
        frames = frames.filter(pl.col("can_id").is_in(list(wanted)))

    def check(index: int) -> None:
        if index % 10_000 == 0:
            ctx.progress(f"Reassembling {index:,} frames", index, frames.height)

    messages, incomplete, segmented = reassemble(frames.iter_rows(), check)
    if not wanted:  # ordinary signal frames often look like single frames: keep only diagnostic-like identifiers
        segmented_ids = {(can_id, extended) for _, can_id, extended in segmented}
        messages = [m for m in messages if (m[3], m[4]) in segmented_ids or _diagnostic(m[3], m[4])]
    rows = [(start, end, interface, f"0x{can_id:x}", can_id, extended, "ISOTP", len(numbers), len(data), data)
            for start, end, interface, can_id, extended, numbers, data in messages]
    ctx.progress("")
    result = ctx.workspace.add(into or f"{dataset}_messages", pl.LazyFrame(rows, schema=SCHEMA, orient="row"))
    notes = [f"Put together {len(rows):,} ISO-TP messages into {result.name}"]
    if incomplete:
        notes.append(f"{incomplete:,} incomplete messages were left out")
    if not wanted:
        notes.append("only diagnostic identifiers and identifiers with multi-frame messages; give ids for others")
    return ActionResult("; ".join(notes), dataset=result.name)
