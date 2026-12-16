import ast
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest
from scapy.layers.can import CAN
from scapy.layers.inet import IP, TCP, UDP
from scapy.layers.l2 import ARP, Ether
from scapy.utils import RawPcapNgWriter, RawPcapReader, RawPcapWriter

from frameharness.core import ActionError, App
from frameharness.modules.network import capture, pcap

SRC = Path(__file__).parents[2] / "src"
UDS_OVER_DOIP = bytes.fromhex("02fd800100000007" "0e80" "1000" "22f190")
FRAMES = [
    bytes(Ether(src="02:00:00:00:00:01", dst="02:00:00:00:00:02") / IP(src="10.0.0.1", dst="10.0.0.2")
          / TCP(sport=50000, dport=13400, flags="PA") / UDS_OVER_DOIP),
    bytes(Ether(src="02:00:00:00:00:04", dst="02:00:00:00:00:05") / IP(src="10.0.0.3", dst="10.0.0.4") / UDP(sport=1, dport=30490)
          / bytes.fromhex("1234800100000009 00010002 01 01 02 00 ff".replace(" ", ""))),
    bytes(Ether(src="02:00:00:00:00:03", dst="ff:ff:ff:ff:ff:ff") / ARP(psrc="10.0.0.9", pdst="10.0.0.1")),
    b"\x01\x02\x03",
]
TIMES = [(1_700_000_000, 1), (1_700_000_000, 999_999), (1_700_000_001, 500_000), (1_700_000_002, 0)]


def write(path, frames=FRAMES, linktype=1, ng=False):
    if ng:
        with RawPcapNgWriter(str(path)) as writer:
            writer.linktype = linktype
            writer.write_header(None)
            for raw, (sec, usec) in zip(frames, TIMES):
                writer._write_packet(raw, linktype=linktype, sec=sec, usec=usec, caplen=len(raw), wirelen=len(raw))
    else:
        with RawPcapWriter(str(path), linktype=linktype) as writer:
            writer.write_header(None)
            for raw, (sec, usec) in zip(frames, TIMES):
                writer.write_packet(raw, sec=sec, usec=usec, caplen=len(raw), wirelen=len(raw))
    return path


def contents(path):
    with RawPcapReader(str(path)) as reader:
        return [(raw, linktype, round(t, 6)) for raw, linktype, t in pcap.records(reader)]


@pytest.fixture
def app():
    app = App()
    yield app
    app.close()


def test_pcap_round_trip_is_byte_for_byte(app, tmp_path):
    source = write(tmp_path / "in.pcap")
    name = app.run("open_file", {"path": str(source)}).dataset
    app.run("export_file", {"dataset": name, "path": str(tmp_path / "out.pcap")})
    assert (tmp_path / "out.pcap").read_bytes() == source.read_bytes()


def test_pcapng_round_trip_keeps_frames_and_times(app, tmp_path):
    source = write(tmp_path / "in.pcapng", ng=True)
    name = app.run("open_file", {"path": str(source)}).dataset
    app.run("export_file", {"dataset": name, "path": str(tmp_path / "out.pcapng")})
    assert contents(tmp_path / "out.pcapng") == contents(source)
    assert [r for r, _, _ in contents(source)] == FRAMES


def test_columns_and_decoders(app, tmp_path):
    app.run("open_file", {"path": str(write(tmp_path / "a.pcap")), "name": "a"})
    rows = app.workspace.get("a").frame().to_dicts()
    assert rows[0]["source"] == "0xe80" and rows[0]["identifier"] == "13400" and rows[0]["data"] == UDS_OVER_DOIP
    assert rows[1]["source"] == "10.0.0.3" and rows[1]["identifier"] == "0x1234"
    assert (rows[2]["protocol"], rows[2]["source"]) == ("ARP", "10.0.0.9")
    assert rows[3]["raw"] == b"\x01\x02\x03"
    for decoder in ("uds", "doip", "someip"):
        app.run("apply_decoder", {"dataset": "a", "decoder": decoder})
    frame = app.workspace.get("a").frame()
    assert frame["uds_service"].to_list() == ["ReadDataByIdentifier", None, None, None]
    assert frame["doip_type"][0] == "diagnostic message" and frame["doip_target"][0] == "0x1000"
    assert frame["someip_service"][1] == "0x1234" and frame["someip_type"][1] == "NOTIFICATION"
    with pytest.raises(ActionError, match="Decoders: "):
        app.run("apply_decoder", {"dataset": "a", "decoder": "nope"})


def test_can_frames_in_a_capture_and_uds_over_isotp(app, tmp_path):
    frame = bytes(CAN(identifier=0x7E0, data=bytes.fromhex("0322f190")))
    app.run("open_file", {"path": str(write(tmp_path / "c.pcap", [frame], linktype=227)), "name": "c"})
    row = app.workspace.get("c").frame().to_dicts()[0]
    assert (row["identifier"], row["length"], row["data"]) == ("0x7e0", 4, bytes.fromhex("0322f190"))
    app.run("apply_decoder", {"dataset": "c", "decoder": "uds"})
    assert app.workspace.get("c").frame()["uds_sid"][0] == "0x22"


def test_messages_per_source_plots(app, tmp_path):
    app.run("open_file", {"path": str(write(tmp_path / "a.pcap")), "name": "a"})
    assert app.run("plot_messages_per_source", {"dataset": "a"}).data["plot"].kind == "bar"


def fake_dumpcap(folder, monkeypatch, body):
    script = folder / "dumpcap"
    script.write_text(f"#!{sys.executable}\nimport sys, time\n{body}")
    script.chmod(0o755)
    monkeypatch.setenv("PATH", f"{folder}:{Path(sys.executable).parent}:/usr/bin:/bin")


def stream(source, forever=True):
    return (f"sys.stdout.buffer.write(open({str(source)!r}, 'rb').read()); sys.stdout.flush()\n"
            + ("time.sleep(60)\n" if forever else ""))


def wait_for(condition, seconds=10):
    end = time.time() + seconds
    while not condition() and time.time() < end:
        time.sleep(0.05)
    assert condition()


def test_capture_fills_a_live_dataset_and_stops(app, tmp_path, monkeypatch):
    fake_dumpcap(tmp_path, monkeypatch, stream(write(tmp_path / "a.pcapng", ng=True)))
    name = app.run("start_capture", {"interfaces": ["lo"]}).dataset
    wait_for(lambda: app.workspace.get(name).row_count() == len(FRAMES))
    with pytest.raises(ActionError, match="already running"):
        app.run("start_capture", {"interfaces": ["lo"]})
    app.run("stop_capture")
    assert app.tasks() == []


def test_capture_keeps_only_the_newest_frames(app, tmp_path, monkeypatch):
    monkeypatch.setattr(capture, "MAX_ROWS", 2)
    fake_dumpcap(tmp_path, monkeypatch, stream(write(tmp_path / "a.pcapng", ng=True), forever=False))
    events = []
    app.subscribe(events.append)
    name = app.run("start_capture", {"interfaces": ["lo"]}).dataset
    wait_for(lambda: app.tasks() == [])
    assert app.workspace.get(name).frame()["raw"].to_list() == FRAMES[-2:]
    wait_for(lambda: any("2 older" in e.data.get("error", "") for e in events if e.kind == "tasks"))


def test_capture_that_cannot_start_says_why(app, tmp_path, monkeypatch):
    fake_dumpcap(tmp_path, monkeypatch, "sys.stderr.write('You do not have permission'); sys.exit(1)\n")
    with pytest.raises(ActionError, match="permission"):
        app.run("start_capture", {"interfaces": ["lo"]})
    assert app.workspace.names() == []


def test_capture_arguments_cannot_become_options(monkeypatch, tmp_path):
    fake_dumpcap(tmp_path, monkeypatch, "")
    with pytest.raises(ActionError):
        capture.command(["-w/etc/x"], None, 60)
    args = capture.command(["lo"], "-w x", 5)
    assert args[1:5] == ["-f", "-w x", "-i", "lo"] and args[-2:] == ["-w", "-"]


def test_the_model_needs_approval_to_capture(app, tmp_path, monkeypatch):
    from pyharness.testing import ScriptedCall, ScriptedModel, ScriptedReply

    from frameharness.core.agent import ChatAgent

    fake_dumpcap(tmp_path, monkeypatch, stream(write(tmp_path / "a.pcapng", ng=True)))
    asked = []

    async def deny(name, arguments):
        asked.append(name)
        return False

    model = ScriptedModel([
        ScriptedReply(calls=[ScriptedCall("0", "load_tools", {"group": "capture"})]), "Loading.",
        ScriptedReply(calls=[ScriptedCall("1", "start_capture", {
            "interfaces": ["lo"], "bpf_filter": None, "duration_s": None, "name": None})]), "Not started."])
    import asyncio

    async def go():
        async for _ in ChatAgent(app, model, approve=deny).converse("capture on lo"):
            pass

    asyncio.run(go())
    assert asked == ["start_capture"] and app.workspace.names() == [] and app.tasks() == []


def test_no_code_can_send_a_packet():
    banned = {"send", "sendp", "sr", "sr1", "srp", "srp1", "sendpfast", "srloop"}
    for path in SRC.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("scapy"):
                assert not banned & {a.name for a in node.names}, path
                assert node.module != "scapy.all" and node.module != "scapy.sendrecv", path
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                assert node.func.id not in banned, path


def test_without_scapy_the_app_starts_and_reports_the_module():
    code = textwrap.dedent("""
        import sys
        class Block:
            def find_spec(self, name, path=None, target=None):
                if name.split(".")[0] == "scapy":
                    raise ImportError("scapy is not installed")
        sys.meta_path.insert(0, Block())
        from frameharness.core import App
        app = App()
        print([f.name for f in app.failures], "open_file" in app.registry.actions)
    """)
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    assert done.stdout.strip() == "['network'] True", done.stderr


def test_the_inspector_follows_the_selected_row(app, tmp_path, settings, qapp):
    from PyQt6.QtCore import Qt

    from frameharness.core import ActionResult
    from frameharness.gui.window import MainWindow

    window = MainWindow(app, settings)
    window.show()
    app.run("open_file", {"path": str(write(tmp_path / "a.pcap")), "name": "a"})
    for _ in range(4):
        window.jobs.wait_idle()
    window.table.selectRow(0)
    window.table.setCurrentIndex(window.model.index(0, 0))
    qapp.processEvents()
    inspector = window.panels["packet_inspector"]
    assert inspector.dump.toPlainText().startswith("0000  02 00 00 00 00 02")
    names = [inspector.layers.topLevelItem(i).text(0) for i in range(inspector.layers.topLevelItemCount())]
    assert names[:3] == ["Ether", "IP", "TCP"]
    controls = window.panels["capture"]
    controls.show_interfaces(ActionResult("1", values=[{"interface": "lo", "description": "Loopback"}]))
    assert controls.chosen() == []
    controls.interfaces.item(0).setCheckState(Qt.CheckState.Checked)
    assert controls.chosen() == ["lo"]
    window.close()
