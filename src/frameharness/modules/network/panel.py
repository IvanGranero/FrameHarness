"""The packet inspector (hex dump and layers of the selected row) and the capture controls."""

from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QFontDatabase
from PyQt6.QtWidgets import (
    QFormLayout, QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem, QPlainTextEdit, QPushButton, QSpinBox, QSplitter,
    QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from frameharness.gui.extension import PanelHost

from .decode import tree


def hex_dump(data: bytes, limit: int = 4096) -> str:
    lines = []
    for start in range(0, min(len(data), limit), 16):
        chunk = data[start:start + 16]
        text = "".join(chr(b) if 32 <= b <= 126 else "." for b in chunk)
        lines.append(f"{start:04x}  {chunk.hex(' '):<47}  {text}")
    if len(data) > limit:
        lines.append(f"… {len(data) - limit} more bytes")
    return "\n".join(lines)


class Inspector(QSplitter):
    def __init__(self, host: PanelHost) -> None:
        super().__init__()
        self.dump = QPlainTextEdit()
        self.dump.setReadOnly(True)
        self.dump.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.dump.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.dump.setPlaceholderText("Select a captured frame to inspect it.")
        self.layers = QTreeWidget()
        self.layers.setHeaderHidden(True)
        self.addWidget(self.dump)
        self.addWidget(self.layers)
        host.selection_changed.connect(self.show_row)

    def show_row(self, row) -> None:
        self.layers.clear()
        raw = (row or {}).get("raw")
        if not isinstance(raw, bytes):
            self.dump.setPlainText("")
            return
        self.dump.setPlainText(hex_dump(raw))
        linktype = row.get("linktype")
        if linktype is None:
            return
        for name, fields in tree(raw, linktype):
            parent = QTreeWidgetItem(self.layers, [name])
            for field, value in fields:
                QTreeWidgetItem(parent, [f"{field}: {value}"])
            parent.setExpanded(True)


class CaptureControls(QWidget):
    def __init__(self, host: PanelHost) -> None:
        super().__init__()
        self.host = host
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        refresh = QPushButton("List interfaces")
        self.interfaces = QListWidget()
        self.interfaces.setAccessibleName("Interfaces to capture from")
        form = QFormLayout()
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("udp port 13400")
        self.duration = QSpinBox()
        self.duration.setRange(1, 86_400)
        self.duration.setValue(60)
        self.duration.setSuffix(" s")
        form.addRow("Filter", self.filter)
        form.addRow("Duration", self.duration)
        buttons = QHBoxLayout()
        start, stop = QPushButton("Start"), QPushButton("Stop")
        buttons.addWidget(start)
        buttons.addWidget(stop)
        layout.addWidget(refresh)
        layout.addWidget(self.interfaces, 1)
        layout.addLayout(form)
        layout.addLayout(buttons)
        refresh.clicked.connect(lambda: host.run_action("list_interfaces", {}, on_done=self.show_interfaces))
        start.clicked.connect(self.start)
        stop.clicked.connect(lambda: host.run_action("stop_capture", {}))

    def show_interfaces(self, result) -> None:
        self.interfaces.clear()
        for value in result.values or []:
            item = QListWidgetItem(value["interface"], self.interfaces)
            item.setToolTip(value["description"])
            item.setCheckState(Qt.CheckState.Unchecked)

    def chosen(self) -> list[str]:
        items = (self.interfaces.item(i) for i in range(self.interfaces.count()))
        return [item.text() for item in items if item.checkState() == Qt.CheckState.Checked]

    def start(self) -> None:
        arguments = {"interfaces": self.chosen(), "duration_s": self.duration.value()}
        if self.filter.text().strip():
            arguments["bpf_filter"] = self.filter.text().strip()
        self.host.run_action("start_capture", arguments)  # no interface chosen: the action says so
