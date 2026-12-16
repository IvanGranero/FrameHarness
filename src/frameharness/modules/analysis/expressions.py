"""Typed conditions and SQL expressions as Polars expressions. Nothing here evaluates Python text."""

from __future__ import annotations

import polars as pl

from frameharness.core import ActionError

OPS = ("eq", "ne", "lt", "le", "gt", "ge", "contains", "regex", "starts_with", "ends_with", "in", "not_in",
       "is_null", "not_null")


def latin1(column: str) -> pl.Expr:
    """A binary column as text with one character per byte, so that regular expressions can search it."""
    return pl.col(column).map_batches(
        lambda s: pl.Series(s.name, [None if v is None else v.decode("latin-1") for v in s], dtype=pl.String),
        return_dtype=pl.String)


def _bytes(value) -> bytes:
    try:
        return bytes.fromhex(str(value).replace(" ", "").replace(":", "").removeprefix("0x"))
    except ValueError:
        raise ActionError(f"'{value}' is not hex; give binary values as hex digits") from None


def literal(value, dtype: pl.DataType) -> pl.Expr:
    """``value``, usually text, as a literal of the column's type."""
    try:
        if dtype == pl.Binary:
            return pl.lit(_bytes(value), dtype=pl.Binary)
        if dtype.is_integer():
            text = str(value).strip()
            number = int(text, 16) if text.lower().startswith("0x") else int(text)
            return pl.lit(number)
        if dtype.is_float() or dtype.is_decimal():
            return pl.lit(float(value))
        if dtype == pl.Boolean:
            text = str(value).strip().lower()
            if text not in ("true", "false", "1", "0"):
                raise ValueError(text)
            return pl.lit(text in ("true", "1"))
        if dtype.is_temporal() and isinstance(value, str):
            return pl.lit(pl.Series([value]).str.strptime(dtype)[0], dtype=dtype)
        if dtype == pl.String or dtype == pl.Categorical or dtype == pl.Enum:
            return pl.lit(str(value))
        return pl.lit(value).cast(dtype)
    except ActionError:
        raise
    except Exception:  # noqa: BLE001 - whatever the conversion raised, say what was expected
        raise ActionError(f"'{value}' is not a value of type {dtype}") from None


def _matches(column: str, dtype: pl.DataType, op: str, value) -> pl.Expr:
    if value is None:
        raise ActionError(f"'{op}' needs a value")
    if dtype == pl.Binary and op != "regex":
        needle = _bytes(value)
        expr = pl.col(column).bin
        return {"contains": expr.contains, "starts_with": expr.starts_with, "ends_with": expr.ends_with}[op](needle)
    text = latin1(column) if dtype == pl.Binary else pl.col(column).cast(pl.String)
    value = str(value)
    if op == "regex":
        return text.str.contains(value)
    if op == "contains":
        return text.str.contains(value, literal=True)
    return text.str.starts_with(value) if op == "starts_with" else text.str.ends_with(value)


def condition_expr(schema: pl.Schema, column: str, op: str, value=None, values=None) -> pl.Expr:
    if column not in schema:
        raise ActionError(f"Unknown column '{column}'. Columns: {', '.join(schema)}")
    if op not in OPS:
        raise ActionError(f"Unknown operator '{op}'. Operators: {', '.join(OPS)}")
    dtype, col = schema[column], pl.col(column)
    if op == "is_null":
        return col.is_null()
    if op == "not_null":
        return col.is_not_null()
    if op in ("contains", "regex", "starts_with", "ends_with"):
        return _matches(column, dtype, op, value)
    if op in ("in", "not_in"):
        items = values if values is not None else ([] if value is None else [value])
        if not items:
            raise ActionError(f"'{op}' needs values")
        found = pl.any_horizontal([col.eq_missing(literal(v, dtype)) for v in items])
        return found if op == "in" else ~found
    if value is None:
        raise ActionError(f"'{op}' needs a value; use is_null or not_null to test for nulls")
    other = literal(value, dtype)
    if dtype == pl.Categorical or dtype == pl.Enum:
        col = col.cast(pl.String)
    return {"eq": col.eq, "ne": col.ne, "lt": col.lt, "le": col.le, "gt": col.gt, "ge": col.ge}[op](other)


def sql_expression(text: str) -> pl.Expr:
    """One SQL expression over the columns, for example ``length * 8 + 1``. It has no table, so it reads nothing else."""
    try:
        return pl.sql_expr(text)
    except Exception as exc:  # noqa: BLE001 - the parser's message quotes the expression, not the data
        raise ActionError(f"Cannot read the expression: {exc}") from None
