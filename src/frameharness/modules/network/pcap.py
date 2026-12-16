"""pcap and pcapng files, keeping every frame's bytes as they are."""

from __future__ import annotations

from pathlib import Path

import polars as pl
from scapy.utils import RawPcapNgWriter, RawPcapReader, RawPcapWriter

from frameharness.core import ActionError, Reader, Writer

from . import decode

CHUNK = 10_000


def records(reader):
    """(bytes, linktype, time in seconds or None) for each frame of a Scapy raw reader."""
    for raw, meta in reader:
        if hasattr(meta, "tshigh"):  # pcapng
            ticks = None if meta.tshigh is None else (meta.tshigh << 32) + meta.tslow
            yield raw, meta.linktype, None if ticks is None else ticks / meta.tsresol
        else:
            yield raw, reader.linktype, meta.sec + meta.usec / (1e9 if reader.nano else 1e6)


def read(path: Path, options) -> pl.LazyFrame:
    progress = options.get("progress") or (lambda *_: None)
    frames, rows, count = [], [], 0
    with RawPcapReader(str(path)) as reader:
        for raw, linktype, time in records(reader):
            rows.append(decode.row(raw, linktype, time))
            if len(rows) == CHUNK:
                frames.append(decode.frame(rows))
                count += len(rows)
                rows = []
                progress(f"Reading {path.name}: {count:,} frames", count)
    frames.append(decode.frame(rows))
    return pl.concat(frames).lazy()


def _frames(lf: pl.LazyFrame):
    schema = lf.collect_schema()
    missing = [c for c in ("raw", "linktype") if c not in schema]
    if missing:
        raise ActionError(f"A capture file needs the column(s) {', '.join(missing)}: export a captured dataset")
    time = pl.col("time") if "time" in schema else pl.lit(None, pl.Float64).alias("time")
    frame = lf.select("raw", "linktype", time).collect()
    types = frame["linktype"].unique().to_list()
    if not types:
        raise ActionError("There are no frames to write")
    if len(types) > 1 or types[0] is None:
        raise ActionError("A capture file holds one link type; filter the dataset to one linktype first")
    return types[0], frame


def write_pcap(lf: pl.LazyFrame, path: Path) -> None:
    linktype, frame = _frames(lf)
    with RawPcapWriter(str(path), linktype=linktype) as writer:
        writer.write_header(None)
        for raw, _, time in frame.iter_rows():
            seconds, micros = divmod(round((time or 0.0) * 1_000_000), 1_000_000)
            writer.write_packet(raw, sec=seconds, usec=micros, caplen=len(raw), wirelen=len(raw))


def write_pcapng(lf: pl.LazyFrame, path: Path) -> None:
    linktype, frame = _frames(lf)
    with RawPcapNgWriter(str(path)) as writer:
        writer.linktype = linktype
        writer.write_header(None)  # section and interface blocks
        for raw, _, time in frame.iter_rows():
            seconds, micros = divmod(round((time or 0.0) * 1_000_000), 1_000_000)
            writer._write_packet(raw, linktype=linktype, sec=seconds, usec=micros, caplen=len(raw), wirelen=len(raw))


READERS = (Reader("pcap", (".pcap", ".pcapng", ".cap", ".pcap.gz", ".pcapng.gz"), read, "Packet captures"),)
WRITERS = (Writer("pcap", (".pcap", ".cap"), write_pcap, "Packet capture, pcap"),
           Writer("pcapng", (".pcapng",), write_pcapng, "Packet capture, pcapng"))
