"""Example: a protocol decoder. ``apply_decoder`` with decoder ``tlv`` reads the first type-length-value record of
the ``data`` column."""

import polars as pl


def decode(row):
    data = row["data"]
    if not data or len(data) < 2 or len(data) < 2 + data[1]:
        return None  # not this protocol: the new columns stay empty
    return {"tlv_type": data[0], "tlv_length": data[1], "tlv_value": data[2:2 + data[1]]}


def register(api) -> None:
    api.contribute("decoder", "tlv", {
        "title": "Type-length-value",
        "inputs": ["data"],
        "output": {"tlv_type": pl.Int64, "tlv_length": pl.Int64, "tlv_value": pl.Binary},
        "decode": decode,
    })
