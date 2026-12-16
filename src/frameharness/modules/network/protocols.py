"""UDS, DoIP and SOME/IP decoders over the ``data`` column (the transport payload, or a CAN frame's bytes)."""

from __future__ import annotations

import struct

import polars as pl

SERVICES = {0x10: "DiagnosticSessionControl", 0x11: "ECUReset", 0x14: "ClearDiagnosticInformation",
            0x19: "ReadDTCInformation", 0x22: "ReadDataByIdentifier", 0x23: "ReadMemoryByAddress",
            0x27: "SecurityAccess", 0x28: "CommunicationControl", 0x29: "Authentication",
            0x2A: "ReadDataByPeriodicIdentifier", 0x2C: "DynamicallyDefineDataIdentifier",
            0x2E: "WriteDataByIdentifier", 0x2F: "InputOutputControlByIdentifier", 0x31: "RoutineControl",
            0x34: "RequestDownload", 0x35: "RequestUpload", 0x36: "TransferData", 0x37: "RequestTransferExit",
            0x3D: "WriteMemoryByAddress", 0x3E: "TesterPresent", 0x85: "ControlDTCSetting", 0x86: "ResponseOnEvent",
            0x87: "LinkControl"}
DOIP_TYPES = {0x0000: "generic NACK", 0x0001: "vehicle identification request", 0x0004: "vehicle announcement",
              0x0005: "routing activation request", 0x0006: "routing activation response",
              0x0007: "alive check request", 0x0008: "alive check response", 0x4001: "entity status request",
              0x4002: "entity status response", 0x4003: "power mode request", 0x4004: "power mode response",
              0x8001: "diagnostic message", 0x8002: "diagnostic ACK", 0x8003: "diagnostic NACK"}
SOMEIP_TYPES = {0x00: "REQUEST", 0x01: "REQUEST_NO_RETURN", 0x02: "NOTIFICATION", 0x80: "RESPONSE", 0x81: "ERROR"}


def _doip_header(data: bytes):
    """(payload type, payload) of a DoIP message, or None."""
    if len(data) < 8 or data[0] ^ data[1] != 0xFF:
        return None
    kind, length = struct.unpack(">HI", data[2:8])
    return kind, data[8:8 + length]


def decode_doip(row):
    data = row["data"] or b""
    header = _doip_header(data)
    if header is None:
        return None
    kind, body = header
    source = target = None
    if kind in (0x8001, 0x8002, 0x8003) and len(body) >= 4:
        source, target = (f"0x{a:04x}" for a in struct.unpack(">HH", body[:4]))
    return {"doip_type": DOIP_TYPES.get(kind, f"0x{kind:04x}"), "doip_source": source, "doip_target": target}


def _uds_bytes(row) -> bytes:
    """The UDS message inside a DoIP diagnostic message or an ISO-TP single frame."""
    data = row["data"] or b""
    if row.get("protocol") == "ISOTP":
        return data  # already put together: the message itself
    header = _doip_header(data)
    if header is not None:
        return header[1][4:] if header[0] == 0x8001 else b""
    if str(row.get("protocol") or "CAN").startswith("CAN") and data:
        if data[0] >> 4 == 0:  # single frame: the length is the low nibble, or the next byte on CAN FD
            length, start = (data[0], 1) if data[0] else (data[1] if len(data) > 1 else 0, 2)
            return data[start:start + length] if length else b""
        return b""  # multi-frame messages are not reassembled
    return b""


def decode_uds(row):
    message = _uds_bytes(row)
    if not message:
        return None
    first, response, code = message[0], False, None
    if first == 0x7F and len(message) >= 3:
        service, response, code = message[1], True, f"0x{message[2]:02x}"
    elif first & 0x40 and first - 0x40 in SERVICES:
        service, response = first - 0x40, True
    else:
        service = first
    if service not in SERVICES:
        return None
    return {"uds_service": SERVICES[service], "uds_sid": f"0x{service:02x}", "uds_response": response,
            "uds_error": code}


def decode_someip(row):
    data = row["data"] or b""
    if len(data) < 16:
        return None
    service, method, length, client, session, version, interface, kind, code = struct.unpack(">HHIHHBBBB", data[:16])
    if version != 1 or length < 8 or (kind & ~0x20) not in SOMEIP_TYPES:
        return None
    return {"someip_service": f"0x{service:04x}", "someip_method": f"0x{method:04x}", "someip_client": client,
            "someip_session": session, "someip_type": SOMEIP_TYPES[kind & ~0x20], "someip_return": code}


DECODERS = {
    "uds": {"title": "UDS (over DoIP or ISO-TP single frames)", "inputs": ["data"], "optional": ["protocol"], "decode": decode_uds,
            "output": {"uds_service": pl.String, "uds_sid": pl.String, "uds_response": pl.Boolean,
                       "uds_error": pl.String}},
    "doip": {"title": "DoIP", "inputs": ["data"], "decode": decode_doip,
             "output": {"doip_type": pl.String, "doip_source": pl.String, "doip_target": pl.String}},
    "someip": {"title": "SOME/IP", "inputs": ["data"], "decode": decode_someip,
               "output": {"someip_service": pl.String, "someip_method": pl.String, "someip_client": pl.Int64,
                          "someip_session": pl.Int64, "someip_type": pl.String, "someip_return": pl.Int64}},
}
