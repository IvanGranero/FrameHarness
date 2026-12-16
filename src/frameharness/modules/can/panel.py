"""Tick identifiers, then keep or remove their frames."""

from __future__ import annotations

import polars as pl
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QPushButton, QVBoxLayout, QWidget

from frameharness.gui.extension import PanelHost

MAX_IDS = 2000


class IdentifierPanel(QWidget):
    def __init__(self, host: PanelHost) -> None:
        super().__init__()
        self.host = host
        self._asked = 0
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        self.note = QLabel()
        self.note.setWordWrap(True)
        self.ids = QListWidget()
        self.ids.setAccessibleName("CAN identifiers")
        buttons = QHBoxLayout()
        self.keep, self.remove = QPushButton("Keep ticked"), QPushButton("Remove ticked")
        buttons.addWidget(self.keep)
        buttons.addWidget(self.remove)
        layout.addWidget(self.note)
        layout.addWidget(self.ids, 1)
        layout.addLayout(buttons)
        self.keep.clicked.connect(lambda: self.apply("in"))
        self.remove.clicked.connect(lambda: self.apply("not_in"))
        host.dataset_changed.connect(self.refresh)
        self.refresh()

    def refresh(self) -> None:
        self._asked += 1
        asked, name = self._asked, self.host.active_dataset()
        self.ids.clear()
        self.note.setText("Shows the identifiers of a CAN dataset.")
        if not name or "can_id" not in self.host.dataset(name).schema():
            return

        def count():
            return (self.host.dataset(name).lazy().group_by("can_id", "identifier").len()
                    .sort("can_id").head(MAX_IDS).collect())

        def show(frame: pl.DataFrame) -> None:
            if asked != self._asked:
                return
            self.ids.clear()
            self.note.setText(f"{frame.height} identifiers")
            for _, identifier, frames in frame.iter_rows():
                item = QListWidgetItem(f"{identifier}  ({frames})", self.ids)
                item.setData(Qt.ItemDataRole.UserRole, identifier)
                item.setCheckState(Qt.CheckState.Unchecked)

        self.host.run_in_background(count, show)

    def ticked(self) -> list[str]:
        items = (self.ids.item(i) for i in range(self.ids.count()))
        return [i.data(Qt.ItemDataRole.UserRole) for i in items if i.checkState() == Qt.CheckState.Checked]

    def apply(self, op: str) -> None:
        values = self.ticked()
        if values:
            self.host.run_action("filter_rows", {"dataset": self.host.active_dataset(),
                                                 "conditions": [{"column": "identifier", "op": op, "values": values}]})
