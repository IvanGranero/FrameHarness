"""Printable strings and base64 inside text or binary values."""

from __future__ import annotations

import base64

import polars as pl

from frameharness.core import Action, ActionResult, Param

from .expressions import latin1
from .rows import DATASET, INTO, apply

BASE64 = r"[A-Za-z0-9+/]{4,}={0,2}"


def _as_text(ctx, dataset: str, column: str) -> pl.Expr:
    binary = ctx.workspace.get(dataset).schema()[column] == pl.Binary
    return latin1(column) if binary else pl.col(column).cast(pl.String)


def extract_strings(ctx, dataset, column, min_length=4, into=None) -> ActionResult:
    pattern = r"[\x20-\x7E]{%d,}" % max(1, min_length)
    name = f"{column}_strings"
    expr = (_as_text(ctx, dataset, column).str.extract_all(pattern).list.join(", ")).alias(name)
    return apply(ctx, dataset, into, "extract_strings", {"column": column, "min_length": min_length},
                 lambda lf: lf.with_columns(expr), f"Added column {name}")


def _decode(found: str) -> str | None:
    if len(found) % 4:
        return None
    try:
        text = base64.b64decode(found, validate=True).decode("utf-8")
    except ValueError:
        return None
    return text if text.isprintable() else None


def decode_base64(ctx, dataset, column, min_length=8, into=None) -> ActionResult:
    name = f"{column}_base64"

    def decode(series: pl.Series) -> pl.Series:
        out = []
        for found in series:
            texts = [t for item in (found if found is not None else []) if len(item) >= min_length
                     if (t := _decode(item)) is not None]
            out.append(", ".join(texts))
        return pl.Series(series.name, out, dtype=pl.String)

    expr = (_as_text(ctx, dataset, column).str.extract_all(BASE64)
            .map_batches(decode, return_dtype=pl.String)).alias(name)
    return apply(ctx, dataset, into, "decode_base64", {"column": column, "min_length": min_length},
                 lambda lf: lf.with_columns(expr), f"Added column {name}")


def register(api) -> None:
    api.add_action(Action(
        "extract_strings", "Extract strings", "Add a column with the printable strings found in another column.",
        (DATASET, Param("column", "column", "Text or binary column"),
         Param("min_length", "int", "Shortest string to keep", required=False, default=4), INTO),
        extract_strings, menu="Find"))
    api.add_action(Action(
        "decode_base64", "Decode base64", "Add a column with the text of base64 found in another column.",
        (DATASET, Param("column", "column", "Text or binary column"),
         Param("min_length", "int", "Shortest base64 text to try", required=False, default=8), INTO),
        decode_base64, menu="Find"))
