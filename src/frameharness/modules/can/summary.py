"""What each CAN identifier does, and how that differs between two recordings."""

from __future__ import annotations

from statistics import median

import polars as pl

from frameharness.core import ActionResult

from .isotp import _frames

MAX_PAYLOADS = 10_000  # distinct payloads remembered per identifier
SUMMARY = pl.Schema({"can_id": pl.UInt32, "extended": pl.Boolean, "identifier": pl.String, "frames": pl.UInt32,
                     "per_second": pl.Float64, "period_ms": pl.Float64, "lengths": pl.String,
                     "distinct_payloads": pl.UInt32, "changing_bytes": pl.String, "first_payload": pl.Binary})
COMPARISON = pl.Schema({"can_id": pl.UInt32, "identifier": pl.String, "frames_before": pl.UInt32,
                        "frames_after": pl.UInt32, "per_second_before": pl.Float64, "per_second_after": pl.Float64,
                        "new_payloads": pl.UInt32, "newly_changing_bytes": pl.String, "bytes_with_new_values": pl.String})


def _positions(found) -> str:
    return ",".join(map(str, sorted(found)))


def statistics(ctx, dataset: str) -> tuple[dict, float]:
    """({(can_id, extended): what was seen}, the length of the recording in seconds, 0 without times)."""
    frames = _frames(ctx.workspace.get(dataset).lazy())
    seen: dict[tuple, dict] = {}
    for index, (time, _, can_id, extended, data) in enumerate(frames.iter_rows()):
        if index % 10_000 == 0:
            ctx.progress(f"Reading {index:,} frames", index, frames.height)
        data = data or b""
        one = seen.get((can_id, extended))
        if one is None:
            one = seen[can_id, extended] = {"frames": 0, "first": data, "payloads": set(), "changing": set(),
                                            "lengths": set(), "values": {}, "gaps": [], "last": None}
        one["frames"] += 1
        one["lengths"].add(len(data))
        if len(one["payloads"]) < MAX_PAYLOADS:
            one["payloads"].add(data)
        first = one["first"]
        if data != first:
            one["changing"].update(i for i in range(max(len(data), len(first))) if data[i:i + 1] != first[i:i + 1])
        for position, value in enumerate(data):
            one["values"].setdefault(position, set()).add(value)
        if time is not None:
            if one["last"] is not None:
                one["gaps"].append(time - one["last"])
            one["last"] = time
    ctx.progress("")
    times = frames["time"].drop_nulls()
    return seen, (times.max() - times.min()) if times.len() > 1 else 0.0


def summarize_can_ids(ctx, dataset, into=None) -> ActionResult:
    seen, seconds = statistics(ctx, dataset)
    rows = [(can_id, extended, f"0x{can_id:x}", one["frames"], one["frames"] / seconds if seconds else None,
             median(one["gaps"]) * 1000 if one["gaps"] else None, _positions(one["lengths"]), len(one["payloads"]),
             _positions(one["changing"]), one["first"])
            for (can_id, extended), one in sorted(seen.items())]
    result = ctx.workspace.add(into or f"{dataset}_ids", pl.LazyFrame(rows, schema=SUMMARY, orient="row"))
    return ActionResult(f"Summarised {len(rows):,} identifiers into {result.name}; byte positions count from 0",
                        dataset=result.name)


def compare_can_recordings(ctx, dataset, other, into=None) -> ActionResult:
    before, before_seconds = statistics(ctx, dataset)
    after, after_seconds = statistics(ctx, other)
    nothing = {"frames": 0, "payloads": set(), "changing": set(), "values": {}}
    rows = []
    for key in sorted(set(before) | set(after)):
        a, b = before.get(key, nothing), after.get(key, nothing)
        new_values = {position for position, values in b["values"].items() if values - a["values"].get(position, set())}
        newly_changing = b["changing"] - a["changing"]
        row = (key[0], f"0x{key[0]:x}", a["frames"], b["frames"],
               a["frames"] / before_seconds if before_seconds else None,
               b["frames"] / after_seconds if after_seconds else None,
               len(b["payloads"] - a["payloads"]), _positions(newly_changing), _positions(new_values))
        only_one = not a["frames"] or not b["frames"]
        rows.append(((not only_one, -len(newly_changing), -len(new_values), -row[6], key), row))
    ordered = [row for _, row in sorted(rows)]
    result = ctx.workspace.add(into or f"{dataset}_vs_{other}", pl.LazyFrame(ordered, schema=COMPARISON, orient="row"))
    return ActionResult(
        f"Compared {len(ordered):,} identifiers into {result.name}, the most changed first: those in only one "
        "recording, then by bytes that started changing. Byte positions count from 0.", dataset=result.name)
