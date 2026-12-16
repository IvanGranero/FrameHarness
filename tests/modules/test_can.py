import struct
import sys
import subprocess
import textwrap
import time

import pytest

from frameharness.core import ActionError, App
from frameharness.modules.can import j1939, logs, monitor

LOG = """(1700000000.000001) can0 123#DEADBEEF
(1700000000.000002) can0 18DAF110#0322F190
(1700000000.000003) can0 123##1000102030405060708090A0B
(1700000000.000004) can0 7FF#R8
(1700000000.000005) can1 001#
this is not a frame
(1700000000.000006) can0 123#ABC
"""


@pytest.fixture
def app():
    app = App()
    yield app
    app.close()


def opened(app, tmp_path, text=LOG, name="a.log"):
    path = tmp_path / name
    path.write_text(text)
    result = app.run("open_file", {"path": str(path), "name": "c"})
    return result, app.workspace.get("c").frame()


def test_reader_and_skipped_lines(app, tmp_path):
    result, frame = opened(app, tmp_path)
    assert "2 lines" in result.message and "not a frame" not in result.message
    assert frame.height == 5
    assert frame["identifier"].to_list() == ["0x123", "0x18daf110", "0x123", "0x7ff", "0x1"]
    assert frame["extended"].to_list() == [False, True, False, False, False]
    assert frame["fd"].to_list() == [False, False, True, False, False]
    assert frame["fd_flags"].to_list() == [None, None, 1, None, None]
    assert frame["rtr"].to_list() == [False, False, False, True, False]
    assert frame["length"].to_list() == [4, 4, 12, 8, 0]
    assert frame["data"][0] == bytes.fromhex("deadbeef")


@pytest.mark.parametrize("line, expected", [
    ("vcan0 123#11", (None, "vcan0", 0x123, 1, False)),
    ("vcan0 123##311", (None, "vcan0", 0x123, 1, True)),
    ("  can0  123   [2]  11 22", (None, "can0", 0x123, 2, False)),
    ("(1.500000)  can0  123   [2]  11 22", (1.5, "can0", 0x123, 2, False)),
])
def test_every_format(app, tmp_path, line, expected):
    _, frame = opened(app, tmp_path, line + "\n")
    row = frame.to_dicts()[0]
    assert (row["time"], row["interface"], row["can_id"], row["length"], row["fd"]) == expected


def test_log_round_trip(app, tmp_path):
    _, frame = opened(app, tmp_path)
    app.run("export_file", {"dataset": "c", "path": str(tmp_path / "out.log")})
    app.run("open_file", {"path": str(tmp_path / "out.log"), "name": "again"})
    assert app.workspace.get("again").frame().equals(frame)
    assert (tmp_path / "out.log").read_text().splitlines()[0] == "(1700000000.000001) can0 123#DEADBEEF"


def test_a_file_without_frames_is_refused(app, tmp_path):
    with pytest.raises(ActionError, match="known CAN log format"):
        opened(app, tmp_path, "hello\n")


def test_j1939_and_messages_per_id(app, tmp_path):
    opened(app, tmp_path, "can0 18FEF100#00\ncan0 0CEA17F9#00\ncan0 123#00\n")
    app.run("apply_decoder", {"dataset": "c", "decoder": "j1939"})
    rows = app.workspace.get("c").frame().to_dicts()
    assert (rows[0]["j1939_pgn"], rows[0]["j1939_source"], rows[0]["j1939_destination"]) == (0xFEF1, 0, None)
    assert (rows[1]["j1939_pgn"], rows[1]["j1939_priority"], rows[1]["j1939_destination"]) == (0xEA00, 3, 0x17)
    assert rows[2]["j1939_pgn"] is None
    assert app.run("plot_messages_per_id", {"dataset": "c"}).data["plot"].kind == "bar"
    assert j1939.decode({"extended": False, "can_id": 1}) is None


class FakeSocket:
    def __init__(self, frames):
        self.frames, self.closed = list(frames), False

    def settimeout(self, seconds):
        pass

    def recvfrom(self, size):
        if self.frames:
            return self.frames.pop(0), ("vcan0", 29)
        time.sleep(0.02)
        raise TimeoutError

    def close(self):
        self.closed = True


def test_monitor_fills_a_live_dataset(app, monkeypatch):
    fake = FakeSocket([struct.pack("=IB3x8s", 0x123, 2, b"\x11\x22"),
                       struct.pack("=IBB2x64s", 0x80000000 | 0x18DAF110, 12, 1, bytes(range(12))),
                       struct.pack("=IB3x8s", 0x20000000 | 1, 8, b""),  # an error frame
                       struct.pack("=IB3x8s", 0x456, 1, b"\x01")])
    monkeypatch.setattr(monitor, "open_socket", lambda interface: fake)
    name = app.run("start_can_monitor", {"interface": "vcan0", "ids": ["0x123", "18DAF110"]}).dataset
    end = time.time() + 5
    while app.workspace.get(name).row_count() < 2 and time.time() < end:
        time.sleep(0.05)
    app.run("stop_can_monitor")
    frame = app.workspace.get(name).frame()
    assert frame.schema == logs.SCHEMA and frame["can_id"].to_list() == [0x123, 0x18DAF110]
    assert frame["data"].to_list() == [b"\x11\x22", bytes(range(12))] and fake.closed and app.tasks() == []


def test_the_monitor_cannot_send():
    source = open(monitor.__file__).read()
    assert ".send" not in source


def test_a_million_lines_without_scapy(tmp_path):
    path = tmp_path / "big.log"
    path.write_text("(1700000000.000001) can0 123#DEADBEEF\n" * 1_000_000)
    code = textwrap.dedent(f"""
        import sys
        from frameharness.core import App
        app = App(entry_points=[e for e in __import__('frameharness.core.modules', fromlist=['x']).discover()
                                if e.name in ('files', 'can')])
        app.run("open_file", {{"path": {str(path)!r}, "name": "c"}})
        print(app.workspace.get("c").row_count(), "scapy" in sys.modules)
    """)
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
    assert done.stdout.strip() == "1000000 False", done.stderr


def test_the_identifier_panel_filters(app, tmp_path, settings, qapp):
    from PyQt6.QtCore import Qt

    from frameharness.gui.window import MainWindow

    window = MainWindow(app, settings)
    opened(app, tmp_path)
    for _ in range(4):
        window.jobs.wait_idle()
    panel = window.panels["can_ids"]
    assert panel.ids.count() == 4
    panel.ids.item(1).setCheckState(Qt.CheckState.Checked)  # 0x123
    panel.apply("in")
    for _ in range(4):
        window.jobs.wait_idle()
    assert window.model.rowCount() == 2
    window.close()
