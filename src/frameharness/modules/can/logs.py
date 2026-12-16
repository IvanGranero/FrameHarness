"""CAN log files (candump and the formats in ``parsing_patterns.json``), parsed with Polars string expressions."""

from __future__ import annotations

import json
import re
from pathlib import Path

import polars as pl

from frameharness.core import ActionError, Reader, Writer

PATTERNS = [p["regex"] for p in json.loads(Path(__file__).with_name("parsing_patterns.json").read_text())["patterns"]]
FIELDS = ("timestamp", "interface", "identifier", "flags", "data", "length", "rtr")
SCHEMA = pl.Schema({"time": pl.Float64, "interface": pl.String, "identifier": pl.String, "can_id": pl.UInt32,
                    "extended": pl.Boolean, "rtr": pl.Boolean, "fd": pl.Boolean, "fd_flags": pl.UInt8,
                    "length": pl.UInt8, "data": pl.Binary})
EFF_MASK = 0x1FFFFFFF


def identifier_text(can_id: int) -> str:
    return f"0x{can_id:x}"


def parse(lines: pl.LazyFrame) -> pl.LazyFrame:
    """The ``line`` column as CAN frames, in ``SCHEMA``. Lines that match no pattern are dropped."""
    text = pl.col("line").str.strip_chars_start()
    matches = [text.str.extract_groups(regex).alias(f"_m{i}") for i, regex in enumerate(PATTERNS)]
    fields = []
    for name in FIELDS:
        chain = None
        for i, regex in enumerate(PATTERNS):  # the first pattern that matches a line decides all its fields
            found = pl.col(f"_m{i}").struct.field("identifier").is_not_null()
            value = (pl.col(f"_m{i}").struct.field(name) if name in re.compile(regex).groupindex
                     else pl.lit(None, pl.String))
            chain = pl.when(found).then(value) if chain is None else chain.when(found).then(value)
        fields.append(chain.alias(name))
    return (lines.select(matches).select(fields).filter(pl.col("identifier").is_not_null())
            .with_columns(pl.col("identifier").str.to_integer(base=16, strict=False).alias("_id"),
                          pl.col("data").str.replace_all(r"\s", "").str.decode("hex", strict=False).alias("_data"))
            .filter(pl.col("_id") <= EFF_MASK, pl.col("_data").is_not_null() | pl.col("rtr").is_not_null())
            .with_columns(pl.col("_data").fill_null(b""))
            .select(
                pl.col("timestamp").cast(pl.Float64).alias("time"),
                pl.col("interface"),
                pl.format("0x{}", pl.col("identifier").str.to_lowercase().str.strip_chars_start("0")
                          .replace("", "0")).alias("identifier"),
                pl.col("_id").cast(pl.UInt32).alias("can_id"),
                (pl.col("identifier").str.len_chars() > 3).alias("extended"),
                pl.col("rtr").is_not_null().alias("rtr"),
                (pl.col("flags").is_not_null() | (pl.col("_data").bin.size() > 8)).alias("fd"),
                pl.col("flags").cast(pl.UInt8).alias("fd_flags"),
                pl.when(pl.col("length").is_not_null() | pl.col("rtr").is_not_null())
                .then(pl.col("length").cast(pl.UInt8, strict=False).fill_null(0))
                .otherwise(pl.col("_data").bin.size().cast(pl.UInt8, strict=False)).alias("length"),
                pl.col("_data").alias("data")))


def read(path: Path, options) -> pl.LazyFrame:
    lines = pl.scan_lines(path, glob=False)
    total = lines.filter(pl.col("line").str.strip_chars() != "").select(pl.len()).collect().item()
    frame = parse(lines).collect()
    skipped = total - frame.height
    if total and not frame.height:
        raise ActionError(f"No line of {path.name} is in a known CAN log format")
    if skipped:
        options.get("note", lambda _: None)(f"{skipped:,} lines that are not CAN frames were skipped")
    return frame.lazy()


def line(time, interface, can_id, extended, rtr, fd, fd_flags, length, data) -> str:
    """One frame as ``candump -L`` writes it."""
    name = f"{can_id:08X}" if extended else f"{can_id:03X}"
    if rtr:
        body = f"#R{length or ''}"
    elif fd:
        body = f"##{fd_flags or 0:X}{data.hex().upper()}"
    else:
        body = f"#{data.hex().upper()}"
    stamp = "" if time is None else f"({time:.6f}) "
    return f"{stamp}{interface} {name}{body}\n"


def write(lf: pl.LazyFrame, path: Path) -> None:
    schema = lf.collect_schema()
    missing = [c for c in ("can_id", "data") if c not in schema]
    if missing:
        raise ActionError(f"A CAN log needs the column(s) {', '.join(missing)}")
    defaults = {"time": pl.lit(None, pl.Float64), "interface": pl.lit("can0"), "extended": pl.col("can_id") > 0x7FF,
                "rtr": pl.lit(False), "fd": pl.col("data").bin.size() > 8, "fd_flags": pl.lit(0, pl.UInt8),
                "length": pl.col("data").bin.size()}
    columns = [pl.col(name) if name in schema else defaults[name].alias(name)
               for name in ("time", "interface", "can_id", "extended", "rtr", "fd", "fd_flags", "length", "data")]
    frame = lf.select(columns).collect()
    with path.open("w", encoding="ascii", errors="replace") as out:
        for row in frame.iter_rows():
            out.write(line(*row))


READERS = (Reader("canlog", (".log", ".candump", ".log.gz"), read, "CAN logs"),)
WRITERS = (Writer("canlog", (".log", ".candump"), write, "CAN log"),)
