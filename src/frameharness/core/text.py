"""Bytes shown as text, the same way in the table and in a column."""

from __future__ import annotations

_PRINTABLE = bytes(b if 0x20 <= b <= 0x7E else ord(".") for b in range(256))


def ascii_text(data: bytes) -> str:
    """One character per byte: the printable ASCII ones as they are, every other byte as a dot."""
    return data.translate(_PRINTABLE).decode("ascii")


def has_ascii(data: bytes) -> bool:
    return any(0x20 <= b <= 0x7E for b in data)
