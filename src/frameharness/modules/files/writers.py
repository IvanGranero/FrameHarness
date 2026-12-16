"""Writers for the same formats. Text formats get binary values as hex and nested values as JSON."""

from __future__ import annotations

import gzip
import json

import polars as pl

from frameharness.core import Writer


def _flat(frame: pl.LazyFrame) -> pl.LazyFrame:
    changes = []
    for name, dtype in frame.collect_schema().items():
        if dtype == pl.Binary:
            changes.append(pl.col(name).bin.encode("hex"))
        elif dtype.is_nested():
            changes.append(pl.col(name).map_elements(
                lambda v: json.dumps(v.to_list() if isinstance(v, pl.Series) else v, default=str),
                return_dtype=pl.String))
    return frame.with_columns(changes) if changes else frame


def _delimited(separator):
    def write(frame, path):
        data = _flat(frame).collect()
        if path.name.endswith(".gz"):
            with gzip.open(path, "wb") as stream:
                data.write_csv(stream, separator=separator)
        else:
            data.write_csv(path, separator=separator)
    return write


def _parquet(frame, path):
    frame.collect().write_parquet(path)


def _json(frame, path):
    _flat(frame).collect().write_json(path)


def _ndjson(frame, path):
    _flat(frame).collect().write_ndjson(path)


def _excel(frame, path):
    _flat(frame).collect().write_excel(path)


WRITERS = (
    Writer("csv", (".csv", ".csv.gz"), _delimited(","), "CSV"),
    Writer("tsv", (".tsv", ".tab", ".tsv.gz"), _delimited("\t"), "Tab separated"),
    Writer("parquet", (".parquet", ".pq"), _parquet, "Parquet"),
    Writer("json", (".json",), _json, "JSON"),
    Writer("ndjson", (".ndjson", ".jsonl"), _ndjson, "JSON lines"),
    Writer("excel", (".xlsx",), _excel, "Excel"),
)
