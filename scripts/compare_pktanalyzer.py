"""Compare FrameHarness's CAN log and CAN pcap parsing with pktAnalyzer's, on generated input.

    venv/bin/python scripts/compare_pktanalyzer.py ../pktAnalyzer --other-python /tmp/venv/bin/python

The other Python needs ``scapy==2.8.0`` and ``pandas``. pktAnalyzer is only read (no bytecode is written).
Exit status 1 when a difference has no known explanation."""

from __future__ import annotations

import argparse
import json
import os
import struct
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

LINES = []
for size in range(9):  # classic frames
    data = bytes(range(0x11, 0x11 + size)).hex().upper()
    spaced = " ".join(data[i:i + 2] for i in range(0, len(data), 2))
    for name in ("123", "18DAF110"):
        LINES += [f"(1700000000.000001) can0 {name}#{data}", f"can0 {name}#{data}"]
        if size:
            LINES += [f"  can0  {name}   [{size}]  {spaced}", f"(1700000000.000002)  can0  {name}   [{size}]  {spaced}"]
for size in (0, 8, 12, 64):  # FD frames
    data = bytes(range(size)).hex().upper()
    LINES += [f"(1700000000.000003) can0 123##1{data}", f"can0 18DAF110##0{data}"]
LINES += ["this is not a frame", "can0 12#11", "can0 123#1", "(1700000000.000004) can0 123#R"]

# (CAN id word, payload), as LINKTYPE_CAN_SOCKETCAN stores them in a capture: identifier in network byte order.
FRAMES = [(0x123, b"\x11\x22"), (0x80000000 | 0x18DAF110, bytes(range(8))), (0x7FF, b"")]

THEIRS = r"""
import json, sys
from scapy.utils import PcapReader
from sniffers.log_parser import Parser
work = json.load(open(sys.argv[1]))
parser = Parser()

def row(packet_data):
    return {"time": packet_data[0], "length": packet_data[4], "identifier": packet_data[6], "data": packet_data[7]}

lines = []
for text in work["lines"]:
    try:
        lines.append(row(parser.protocols.handle_packet(parser.parse_packet(text))))
    except Exception:
        lines.append(None)
with PcapReader(work["pcap"]) as reader:
    frames = [row(parser.protocols.handle_packet(p)) for p in reader]
json.dump({"lines": lines, "pcap": frames}, open(sys.argv[2], "w"), default=str)
"""


def write_pcap(path: Path) -> None:
    out = struct.pack("<IHHIIII", 0xA1B2C3D4, 2, 4, 0, 0, 65535, 227)
    for index, (word, data) in enumerate(FRAMES):
        frame = struct.pack(">IB3x", word, len(data)) + data.ljust(8, b"\0")
        out += struct.pack("<IIII", 1_700_000_000, index, len(frame), len(frame)) + frame
    path.write_bytes(out)


def ours(pcap: Path) -> dict:
    import polars as pl

    from frameharness.modules.can import logs
    from frameharness.modules.network.pcap import read

    def row(found):
        return {"time": found["time"], "length": found["length"], "identifier": found["identifier"],
                "data": found["data"].hex()}

    lines = []
    for text in LINES:
        frame = logs.parse(pl.LazyFrame({"line": [text]})).collect()
        lines.append({**row(frame.row(0, named=True)), "rtr": frame["rtr"][0]} if frame.height else None)
    return {"lines": lines, "pcap": [row(r) for r in read(pcap, {}).collect().iter_rows(named=True)]}


def explain(source: str, field: str, text: str, mine, theirs) -> str:
    """Why a difference is expected, or an empty string."""
    if source == "log" and mine and mine.get("rtr") and theirs is None:
        return "pktAnalyzer has no remote-frame pattern and drops the line"
    if mine is None or theirs is None:
        return ""
    if field == "time" and source == "log" and not text.lstrip().startswith("("):
        return "no timestamp in the line: pktAnalyzer invents the current time, FrameHarness leaves it empty"
    classic_over_4 = source == "log" and "##" not in text and mine["length"] > 4
    if field == "time" and classic_over_4:
        return "classic frame over 4 bytes: pktAnalyzer re-reads it as a new CAN packet and loses its time"
    if source == "log" and (classic_over_4 or ("##" in text and mine["length"] <= 8)):
        return "pktAnalyzer sends it down its CANFD path (16 byte frames are re-read as classic CAN, bytes swapped)"
    if source == "pcap" and field == "time" and mine["length"] == 8:
        return "16 byte frame: pktAnalyzer re-reads it as a new CAN packet and loses the capture time"
    if source == "pcap" and field == "identifier":
        return "pktAnalyzer sets swap-bytes=True, which reverses the identifier of a network-order capture"
    return ""


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("pktanalyzer", type=Path)
    parser.add_argument("--other-python", default=sys.executable)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        work, out, pcap = Path(folder, "in.json"), Path(folder, "out.json"), Path(folder, "can.pcap")
        write_pcap(pcap)
        work.write_text(json.dumps({"lines": LINES, "pcap": str(pcap)}))
        subprocess.run([args.other_python, "-c", THEIRS, str(work), str(out)], cwd=args.pktanalyzer, check=True,
                       env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "PYTHONPATH": str(args.pktanalyzer.resolve())},
                       stdout=subprocess.DEVNULL)
        theirs, mine = json.loads(out.read_text()), ours(pcap)
    found, unexplained, compared = Counter(), [], 0
    for source, key, texts in (("log", "lines", LINES), ("pcap", "pcap", [f"frame {i}" for i in range(len(FRAMES))])):
        for text, a, b in zip(texts, mine[key], theirs[key], strict=True):
            compared += 1
            if a is None and b is None:
                continue
            fields = ["accepted"] if a is None or b is None else ["time", "length", "identifier", "data"]
            for field in fields:
                if field != "accepted":
                    same = (abs((a[field] or 0) - float(b[field])) < 1e-5 if field == "time"
                            else str(a[field]) == str(b[field]))
                    if same:
                        continue
                reason = explain(source, field, text, a, b)
                if reason:
                    found[(source, field, reason)] += 1
                else:
                    unexplained.append((source, field, text, a and a.get(field), b and b.get(field)))
    print(f"Compared {compared} inputs.")
    for (source, field, reason), count in sorted(found.items()):
        print(f"expected  {count:3}x  {source:4} {field:10} {reason}")
    for item in unexplained:
        print("UNEXPLAINED  source={} field={} input={!r} ours={!r} theirs={!r}".format(*item))
    print(f"{len(unexplained)} unexplained difference(s).")
    return 1 if unexplained else 0


if __name__ == "__main__":
    sys.exit(main())
