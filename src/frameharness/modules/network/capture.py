"""Passive capture. ``dumpcap`` (which holds the capture permission) reads the interface and pipes pcapng to us.
Nothing here can send a packet."""

from __future__ import annotations

import queue
import shutil
import subprocess
import tempfile
import threading

from scapy.utils import RawPcapReader

from frameharness.core import ActionError, ActionResult

from . import decode
from .pcap import records

TASK = "capture"
MAX_ROWS = 200_000
BATCH_SECONDS = 0.25
MAX_DURATION = 86_400


def _dumpcap() -> str:
    path = shutil.which("dumpcap")
    if not path:
        raise ActionError("dumpcap was not found; install Wireshark's capture tool (see docs/capture-setup.md)")
    return path


def list_interfaces(ctx) -> ActionResult:
    done = subprocess.run([_dumpcap(), "-D"], capture_output=True, text=True, timeout=15, check=False)
    if done.returncode:
        raise ActionError(f"dumpcap could not list interfaces: {done.stderr.strip()[:500]}")
    values = []
    for line in done.stdout.splitlines():
        _, _, rest = line.partition(". ")
        name, _, note = rest.partition(" ")
        if name:
            values.append({"interface": name, "description": note.strip("()")})
    return ActionResult(f"{len(values)} interfaces", values=values)


def command(interfaces: list[str], bpf_filter: str | None, duration_s: int) -> list[str]:
    """An argument list, never a shell line."""
    if not interfaces or any(not name or name.startswith("-") for name in interfaces):
        raise ActionError("Give one or more interface names (see list_interfaces)")
    if not 1 <= duration_s <= MAX_DURATION:
        raise ActionError(f"duration_s is between 1 and {MAX_DURATION}")
    args = [_dumpcap()]
    if bpf_filter:
        args += ["-f", bpf_filter]  # before the first -i: applies to every interface
    for name in interfaces:
        args += ["-i", name]
    return [*args, "-a", f"duration:{duration_s}", "-q", "-w", "-"]


def _stderr(log) -> str:
    log.seek(0)
    return log.read().decode(errors="replace").strip()[:1200]  # dumpcap says what failed first


def start_capture(ctx, interfaces, bpf_filter=None, duration_s=60, name=None) -> ActionResult:
    args = command(interfaces, bpf_filter, duration_s)
    if TASK in ctx.app.tasks():
        raise ActionError("A capture is already running; stop it first")
    log = tempfile.TemporaryFile()
    process = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=log)
    try:
        reader = RawPcapReader(process.stdout)  # waits for dumpcap to open the interface and write the header
    except Exception as exc:
        process.kill()
        process.wait()
        reason = _stderr(log) or type(exc).__name__
        log.close()
        raise ActionError(f"Capture did not start: {reason}") from None
    workspace = ctx.workspace
    dataset = workspace.add(name or "capture", decode.frame([]).lazy(), appendable=True)
    ctx.spawn(TASK, lambda stop: _collect(workspace, dataset.name, process, reader, log, stop))
    return ActionResult(f"Capturing into {dataset.name} for up to {duration_s} s", dataset=dataset.name)


def _collect(workspace, name, process, reader, log, stop: threading.Event) -> None:
    pending: queue.Queue = queue.Queue(maxsize=50_000)
    failure: list[BaseException] = []

    def read() -> None:
        try:
            for record in records(reader):
                while not stop.is_set():
                    try:
                        pending.put(record, timeout=0.1)
                        break
                    except queue.Full:
                        continue
                if stop.is_set():
                    break
        except Exception as exc:  # noqa: BLE001 - reported after the last batch
            failure.append(exc)

    thread = threading.Thread(target=read, daemon=True)
    thread.start()
    dropped = 0
    try:
        while True:
            finished = stop.wait(BATCH_SECONDS) or not thread.is_alive()
            rows = []
            while len(rows) < 20_000:
                try:
                    raw, linktype, time = pending.get_nowait()
                except queue.Empty:
                    break
                rows.append(decode.row(raw, linktype, time))
            if rows:
                dropped += workspace.append(name, decode.frame(rows), max_rows=MAX_ROWS)
            if finished and (stop.is_set() or pending.empty()):
                break
    finally:
        stopped = stop.is_set()
        stop.set()
        if process.poll() is None:
            process.terminate()
        try:
            process.wait(5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        thread.join(5)
        message = _stderr(log)
        log.close()
    if not stopped and process.returncode:
        raise RuntimeError(f"dumpcap stopped with code {process.returncode}: {message}")
    if failure and not stopped:
        raise failure[0]
    if dropped:
        raise RuntimeError(f"Only the newest {MAX_ROWS:,} frames are kept; {dropped:,} older ones were dropped")


def stop_capture(ctx) -> ActionResult:
    if TASK not in ctx.app.tasks():
        return ActionResult("No capture is running")
    ctx.app.stop_task(TASK)
    return ActionResult("Capture stopped")
