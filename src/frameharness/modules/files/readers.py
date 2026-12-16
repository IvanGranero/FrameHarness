"""CSV, TSV, Parquet, JSON, NDJSON and Excel. Polars lazy scans where they exist."""

from __future__ import annotations

import glob

import polars as pl

from frameharness.core import Reader


def _csv(path, options):
    return pl.scan_csv(path, infer_schema_length=10_000, glob=False)


def _tsv(path, options):
    return pl.scan_csv(path, separator="\t", infer_schema_length=10_000, glob=False)


def _parquet(path, options):
    return pl.scan_parquet(path, glob=False)


def _ndjson(path, options):
    return pl.scan_ndjson(glob.escape(str(path)), infer_schema_length=10_000)  # [ ] in a name is not a pattern


def _json(path, options):
    return pl.read_json(path, infer_schema_length=10_000).lazy()


def _excel(path, options):
    return pl.read_excel(path, sheet_id=1, engine="calamine").lazy()


READERS = (
    Reader("csv", (".csv", ".csv.gz"), _csv, "CSV"),
    Reader("tsv", (".tsv", ".tab", ".tsv.gz"), _tsv, "Tab separated"),
    Reader("parquet", (".parquet", ".pq"), _parquet, "Parquet"),
    Reader("json", (".json",), _json, "JSON"),
    Reader("ndjson", (".ndjson", ".jsonl"), _ndjson, "JSON lines"),
    Reader("excel", (".xlsx", ".xlsm", ".xls"), _excel, "Excel"),
)
