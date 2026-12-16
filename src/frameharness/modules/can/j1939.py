"""The J1939 decoder: priority, parameter group number and addresses from a 29-bit identifier."""

from __future__ import annotations

import polars as pl


def decode(row):
    if not row["extended"] or row["can_id"] is None:
        return None
    can_id = row["can_id"]
    page, pdu_format, specific = (can_id >> 24) & 3, (can_id >> 16) & 0xFF, (can_id >> 8) & 0xFF
    addressed = pdu_format < 240  # below 240 the next byte is a destination, not part of the group number
    return {"j1939_priority": (can_id >> 26) & 7,
            "j1939_pgn": (page << 16) | (pdu_format << 8) | (0 if addressed else specific),
            "j1939_source": can_id & 0xFF,
            "j1939_destination": specific if addressed else None}


DECODER = {"title": "J1939", "inputs": ["can_id", "extended"], "decode": decode,
           "output": {name: pl.Int64 for name in
                      ("j1939_priority", "j1939_pgn", "j1939_source", "j1939_destination")}}
