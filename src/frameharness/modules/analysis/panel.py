"""The filter list: a column, its values with their counts, and a click or arrow key to filter by one."""

from __future__ import annotations

import polars as pl
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QAbstractItemView, QComboBox, QLabel, QLineEdit, QListWidget, QListWidgetItem, QVBoxLayout, QWidget,
)

from frameharness.gui.extension import PanelHost

LIMIT = 1000
ALL = "(all rows)"
VALUE = Qt.ItemDataRole.UserRole


def _text(value) -> str | None:
    if value is None:
        return None
    return value.hex() if isinstance(value, bytes) else str(value)


class FilterPanel(QWidget):
    def __init__(self, host: PanelHost) -> None:
        super().__init__()
        self.host = host
        self._shown: tuple | None = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search all columns…  (Ctrl+F)")
        self.search.setAccessibleName("Search all columns")
        self.search.setClearButtonEnabled(True)
        self.search.returnPressed.connect(self.run_search)
        QShortcut(QKeySequence.StandardKey.Find, self, context=Qt.ShortcutContext.WindowShortcut).activated.connect(
            self._focus_search)
        self.column = QComboBox()
        self.values = QListWidget()
        # Click for one value, Ctrl+click to add or take away one, Shift+click for a range.
        self.values.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.note = QLabel()
        self.note.setWordWrap(True)
        layout.addWidget(self.search)
        layout.addWidget(self.column)
        layout.addWidget(self.values, 1)
        layout.addWidget(self.note)
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(150)
        self._debounce.timeout.connect(self._filter)
        self.column.currentTextChanged.connect(lambda _text: self._load_values())
        self.values.itemSelectionChanged.connect(self._debounce.start)
        host.dataset_changed.connect(self.refresh)

    def _focus_search(self) -> None:
        self.host.show_panel("filters")
        self.search.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self.search.selectAll()

    def run_search(self) -> None:
        """Each search takes the place of the one before; an empty box takes the search away."""
        name = self.host.active_dataset()
        if not name:
            return
        text = self.search.text().strip()
        if text:
            self.host.run_action("search", {"dataset": name, "text": text, "replace_previous": True})
            return
        steps = self.host.dataset(name).steps
        if steps and steps[-1].action == "search":
            self.host.run_action("undo", {"dataset": name})

    def _source(self):
        """The active dataset and how many of its steps come before the quick filter."""
        name = self.host.active_dataset()
        if not name:
            return None, 0
        dataset = self.host.dataset(name)
        steps = len(dataset.steps)
        if steps and dataset.steps[-1].action == "filter_value":
            steps -= 1
        return dataset, steps

    def refresh(self) -> None:
        """Reload only when the data under the quick filter changed, so that moving through the list keeps its place."""
        dataset, steps = self._source()
        key = None if dataset is None else (
            dataset.name, tuple(id(s) for s in dataset.steps[:steps]), dataset.version if dataset.appendable else 0)
        if key == self._shown:
            return
        self._shown = key
        previous = self.column.currentText()
        self.column.blockSignals(True)
        self.column.clear()
        if dataset is not None:
            self.column.addItems(list(dataset.lazy(steps).collect_schema()))
            if previous and self.column.findText(previous) >= 0:
                self.column.setCurrentText(previous)
        self.column.blockSignals(False)
        self._load_values()

    def _load_values(self) -> None:
        dataset, steps = self._source()
        column = self.column.currentText()
        self.values.clear()
        self.note.setText("")
        if dataset is None or not column:
            return
        frame = dataset.lazy(steps)
        show = self.host.contributions("column_format").get(column, _text)

        def work():
            count = "count" if column != "count" else "rows"
            return (frame.group_by(column).agg(pl.len().alias(count))
                    .sort([count, column], descending=[True, False]).head(LIMIT + 1).collect().rows())

        def done(rows):
            if column != self.column.currentText() or self.values.count():
                return
            self.values.blockSignals(True)
            first = QListWidgetItem(ALL)
            self.values.addItem(first)
            for value, count in rows[:LIMIT]:
                shown = "null" if value is None else show(value)[:80]
                item = QListWidgetItem(f"{shown}  ({count:,})")
                item.setData(VALUE, (_text(value),))
                self.values.addItem(item)
            self.values.blockSignals(False)
            if len(rows) > LIMIT:
                self.note.setText(f"The {LIMIT:,} most frequent values are listed.")

        self.host.run_in_background(work, done)

    def _filter(self) -> None:
        dataset, steps = self._source()
        item = self.values.currentItem()
        if dataset is None or item is None:
            return
        chosen = [i.data(VALUE) for i in self.values.selectedItems() if i.data(VALUE) is not None]
        if item.data(VALUE) is None or not chosen:  # "(all rows)", or nothing left selected
            if len(dataset.steps) > steps:
                self.host.run_action("undo", {"dataset": dataset.name}, on_done=lambda _r: None)
            return
        values = [value for value, in chosen if value is not None]
        self.host.run_action("filter_value", {"dataset": dataset.name, "column": self.column.currentText(),
                                              "values": values or None, "nulls": len(values) < len(chosen)},
                             on_done=lambda _r: None)
