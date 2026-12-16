"""Ctrl+K: every command of the window in one searchable list (from CodeAnalyzer)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from PyQt6.QtCore import QEvent, Qt
from PyQt6.QtWidgets import QApplication, QDialog, QLineEdit, QListWidget, QListWidgetItem, QVBoxLayout, QWidget


@dataclass(frozen=True)
class Command:
    label: str
    run: Callable[[], object]
    shortcut: str = ""
    available: bool = True  # an unavailable command is not offered


def matches(query: str, label: str) -> bool:
    """Every word of the query appears in the label, in any order."""
    text = label.casefold()
    return all(word in text for word in query.casefold().split())


class CommandPalette(QDialog):
    def __init__(self, commands: list[Command], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("commandPalette")
        self.setWindowTitle("Commands")
        self.resize(520, 380)
        self._commands = [command for command in commands if command.available]
        layout = QVBoxLayout(self)
        self.search = QLineEdit()
        self.search.setObjectName("paletteSearch")
        self.search.setPlaceholderText("Type a command…")
        self.search.setAccessibleName("Search commands")
        self.list = QListWidget()
        self.list.setObjectName("paletteList")
        self.list.setAccessibleName("Commands")
        layout.addWidget(self.search)
        layout.addWidget(self.list, 1)
        self.search.textChanged.connect(self._filter)
        self.search.returnPressed.connect(self._run_current)
        self.search.installEventFilter(self)
        self.list.itemActivated.connect(lambda _item: self._run_current())
        self._filter("")
        self.search.setFocus()

    def _filter(self, query: str) -> None:
        self.list.clear()
        for command in self._commands:
            if matches(query, command.label):
                item = QListWidgetItem(
                    f"{command.label}    {command.shortcut}" if command.shortcut else command.label)
                item.setData(Qt.ItemDataRole.UserRole, command)
                self.list.addItem(item)
        self.list.setCurrentRow(0)

    def eventFilter(self, watched, event) -> bool:
        """Up and Down move through the list while the cursor stays in the search box."""
        if watched is self.search and event.type() == QEvent.Type.KeyPress \
                and event.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down):
            QApplication.sendEvent(self.list, event)
            return True
        return super().eventFilter(watched, event)

    def _run_current(self) -> None:
        item = self.list.currentItem()
        if item is None:
            return
        command = item.data(Qt.ItemDataRole.UserRole)
        self.accept()
        command.run()
