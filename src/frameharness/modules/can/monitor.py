"""Live CAN monitoring over a SocketCAN raw socket. It only reads: nothing here can send a frame."""

from __future__ import annotations

import socket
import struct
import threading
import time

import polars as pl

from frameharness.core import ActionError, ActionResult

from .logs import EFF_MASK, SCHEMA, identifier_text

TASK = "can-monitor"
MAX_ROWS = 200_000
BATCH_SECONDS = 0.25
EFF_FLAG, RTR_FLAG, ERR_FLAG = 0x80000000, 0x40000000, 0x20000000
CLASSIC, FD = struct.Struct("=IB3x8s"), struct.Struct("=IBB2x64s")  # struct can_frame and canfd_frame


def open_socket(interface: str):
    """A receive socket; ``any`` listens on every CAN interface."""
    try:
        sock = socket.socket(socket.AF_CAN, socket.SOCK_RAW, socket.CAN_RAW)
    except (AttributeError, OSError) as exc:
        raise ActionError(f"SocketCAN is not available here: {exc}") from None
    try:
        sock.setsockopt(socket.SOL_CAN_RAW, socket.CAN_RAW_FD_FRAMES, 1)
        sock.bind(("" if interface == "any" else interface,))
    except OSError as exc:
        sock.close()
        raise ActionError(f"Cannot listen on '{interface}': {exc.strerror or exc}") from None
    return sock


def decode_frame(raw: bytes, interface: str, when: float) -> tuple | None:
    """One row in the order of ``SCHEMA``; None for error frames and unknown sizes."""
    if len(raw) == CLASSIC.size:
        word, length, data = CLASSIC.unpack(raw)
        fd, flags = False, None
    elif len(raw) == FD.size:
        word, length, flags, data = FD.unpack(raw)
        fd = True
    else:
        return None
    if word & ERR_FLAG:
        return None
    extended, rtr = bool(word & EFF_FLAG), bool(word & RTR_FLAG)
    can_id = word & (EFF_MASK if extended else 0x7FF)
    data = b"" if rtr else data[:length]
    return (when, interface, identifier_text(can_id), can_id, extended, rtr, fd, flags, length, data)


def _frame(rows) -> pl.DataFrame:
    return pl.DataFrame(rows, schema=SCHEMA, orient="row")


def start_can_monitor(ctx, interface, ids=None, duration_s=60, name=None) -> ActionResult:
    try:
        wanted = {int(text, 16) for text in ids or []}
    except ValueError:
        raise ActionError("ids are hexadecimal CAN identifiers, for example 0x123") from None
    if not 1 <= duration_s <= 86_400:
        raise ActionError("duration_s is between 1 and 86400")
    if TASK in ctx.app.tasks():
        raise ActionError("A CAN monitor is already running; stop it first")
    sock = open_socket(interface)
    workspace = ctx.workspace
    dataset = workspace.add(name or "can_live", _frame([]).lazy(), appendable=True)
    ctx.spawn(TASK, lambda stop: _collect(workspace, dataset.name, sock, interface, wanted, duration_s, stop))
    return ActionResult(f"Listening on {interface} into {dataset.name} for up to {duration_s} s", dataset=dataset.name)


def _collect(workspace, name, sock, interface, wanted, duration_s, stop: threading.Event) -> None:
    rows, dropped = [], 0
    end = time.monotonic() + duration_s
    flush_at = time.monotonic() + BATCH_SECONDS
    try:
        sock.settimeout(0.1)
        while not stop.is_set() and time.monotonic() < end:
            try:
                raw, address = sock.recvfrom(FD.size)
            except TimeoutError:
                pass
            else:
                row = decode_frame(raw, address[0] if address and address[0] else interface, time.time())
                if row and (not wanted or row[3] in wanted):
                    rows.append(row)
            if rows and (time.monotonic() >= flush_at or len(rows) >= 20_000):
                dropped += workspace.append(name, _frame(rows), max_rows=MAX_ROWS)
                rows, flush_at = [], time.monotonic() + BATCH_SECONDS
        if rows:
            dropped += workspace.append(name, _frame(rows), max_rows=MAX_ROWS)
    finally:
        sock.close()
    if dropped:
        raise RuntimeError(f"Only the newest {MAX_ROWS:,} frames are kept; {dropped:,} older ones were dropped")


def stop_can_monitor(ctx) -> ActionResult:
    if TASK not in ctx.app.tasks():
        return ActionResult("No CAN monitor is running")
    ctx.app.stop_task(TASK)
    return ActionResult("CAN monitor stopped")
