"""Scapy dissection of one frame into the columns of a capture dataset."""

from __future__ import annotations

import polars as pl
from scapy.config import conf
from scapy.contrib import isotp  # noqa: F401 - importing a layer makes Scapy dissect it
from scapy.contrib.automotive import doip, someip, uds  # noqa: F401
from scapy.contrib.automotive.xcp import xcp  # noqa: F401
from scapy.layers import http  # noqa: F401
from scapy.layers.can import CAN
from scapy.layers.inet import IP, TCP, UDP
from scapy.layers.inet6 import IPv6
from scapy.layers.l2 import ARP, Ether
from scapy.packet import NoPayload, Padding, Raw

SCHEMA = pl.Schema({"time": pl.Float64, "source": pl.String, "destination": pl.String, "protocol": pl.String,
                    "length": pl.UInt32, "info": pl.String, "identifier": pl.String, "data": pl.Binary,
                    "raw": pl.Binary, "linktype": pl.UInt16})
MAX_LAYERS = 32


def dissect(raw: bytes, linktype: int):
    """The Scapy packet of one frame; bytes that cannot be dissected stay ``Raw``."""
    try:
        return conf.l2types.num2layer.get(linktype, Raw)(raw)
    except Exception:  # noqa: BLE001 - a malformed frame must not stop a capture
        return Raw(raw)


def layers(packet):
    for _ in range(MAX_LAYERS):
        if packet is None or isinstance(packet, NoPayload):
            return
        yield packet
        packet = packet.payload


def row(raw: bytes, linktype: int, time: float | None) -> tuple:
    """One row, in the order of ``SCHEMA``."""
    packet = dissect(raw, linktype)
    source = destination = identifier = protocol = ""
    data, length = b"", len(raw)
    try:
        for layer in layers(packet):
            if isinstance(layer, Padding):
                continue
            if not isinstance(layer, Raw):
                name = layer.__class__.__name__
                protocol = "UDS" if name.startswith("UDS") else name
            if isinstance(layer, (Ether, IP, IPv6)):
                source, destination = str(layer.src), str(layer.dst)
            elif isinstance(layer, ARP):
                source, destination = str(layer.psrc), str(layer.pdst)
            elif isinstance(layer, (TCP, UDP)):
                identifier, data = str(layer.dport), layer.payload.original
            elif isinstance(layer, CAN):
                identifier, data = hex(layer.identifier), bytes(layer.data)
                length = len(data)
            elif isinstance(layer, doip.DoIP) and layer.payload_type in (0x8001, 0x8002, 0x8003):
                source, destination = hex(layer.source_address), hex(layer.target_address)
            elif isinstance(layer, someip.SOMEIP):
                identifier = f"0x{layer.srv_id:04x}"
            elif isinstance(layer, Raw) and not data and not identifier:
                data = layer.load
        info = packet.summary()
    except Exception as exc:  # noqa: BLE001 - keep the frame, say why it is not explained
        info = f"not dissected: {type(exc).__name__}"
    return (time, source, destination, protocol or "Raw", length, info, identifier, bytes(data), raw, linktype)


def frame(rows: list[tuple]) -> pl.DataFrame:
    return pl.DataFrame(rows, schema=SCHEMA, orient="row")


def tree(raw: bytes, linktype: int) -> list[tuple[str, list[tuple[str, str]]]]:
    """For the inspector: each layer's name with its fields and values."""
    found = []
    for layer in layers(dissect(raw, linktype)):
        fields = []
        for name, value in layer.fields.items():
            fields.append((name, repr(value)[:300]))
        found.append((layer.__class__.__name__, fields))
    return found
