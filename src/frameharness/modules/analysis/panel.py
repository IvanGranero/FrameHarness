"""The filter list: a column, its values with their counts, and a click or arrow key to filter by one."""

from __future__ import annotations

import polars as pl
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QColor, QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QAbstractItemView, QComboBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from frameharness.gui.extension import MUTED, PanelHost

LIMIT = 1000
ALL = "(all rows)"
TIMES = ("time", "end_time")  # seconds: a range may also be given from the start of the data, as +10
VALUE = Qt.ItemDataRole.UserRole


def _by_value(column: str, dtype: pl.DataType) -> list[pl.Expr]:
    """Sort keys that put values in the order a reader expects."""
    if dtype == pl.String:  # hex numbers such as identifiers go by their value: 0x2 before 0x100
        number = pl.col(column).str.strip_prefix("0x").str.to_integer(base=16, strict=False)
        return [pl.when(pl.col(column).str.starts_with("0x")).then(number), pl.col(column).str.to_lowercase(),
                pl.col(column)]
    return [pl.col(column)]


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
        self._by_rows = False  # listed by the number of rows instead of by value
        self._descending = False
        self._wanted = 0  # the latest listing asked for
        self.values = QTreeWidget()
        self.values.setColumnCount(2)
        self.values.setHeaderLabels(["Value", "Rows"])
        self.values.setRootIsDecorated(False)
        self.values.setUniformRowHeights(True)
        header = self.values.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionsClickable(True)
        header.setSortIndicatorShown(True)
        header.setSortIndicator(0, Qt.SortOrder.AscendingOrder)
        header.sectionClicked.connect(self._sort)
        # Click for one value, Ctrl+click to add or take away one, Shift+click for a range.
        self.values.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.find = QLineEdit()
        self.find.setPlaceholderText("Find a value…")
        self.find.setAccessibleName("Find a value in the list")
        self.find.setClearButtonEnabled(True)
        self.range = QWidget()
        bounds = QHBoxLayout(self.range)
        bounds.setContentsMargins(0, 0, 0, 0)
        self.low, self.high = QLineEdit(), QLineEdit()
        for edit, name in ((self.low, "From"), (self.high, "To")):
            edit.setAccessibleName(f"{name} value of the range")
            edit.setClearButtonEnabled(True)
            edit.returnPressed.connect(self._filter_range)
            bounds.addWidget(edit)
        self.range.hide()
        self._start: float | None = None  # the earliest time, for a range given as +seconds
        self.note = QLabel()
        self.note.setWordWrap(True)
        layout.addWidget(self.search)
        layout.addWidget(self.column)
        layout.addWidget(self.range)
        layout.addWidget(self.find)
        layout.addWidget(self.values, 1)
        layout.addWidget(self.note)
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(150)
        self._debounce.timeout.connect(self._filter)
        self.column.currentTextChanged.connect(lambda _text: self._column_chosen())
        self._finding = QTimer(self)
        self._finding.setSingleShot(True)
        self._finding.setInterval(250)
        self._finding.timeout.connect(lambda: self._load_values(keep=self._selected()))
        self.find.textChanged.connect(lambda _text: self._finding.start())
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
        if self.column.currentText() != previous:
            self._column_chosen()
        else:
            self._load_values()

    def _sort(self, section: int) -> None:
        """A click on a header lists by it; a second click turns the order round. Rows start with the most."""
        by_rows = section == 1
        self._descending = not self._descending if by_rows == self._by_rows else by_rows
        self._by_rows = by_rows
        self.values.header().setSortIndicator(
            section, Qt.SortOrder.DescendingOrder if self._descending else Qt.SortOrder.AscendingOrder)
        self._load_values(keep=self._selected())

    def _selected(self) -> set:
        return {item.data(0, VALUE) for item in self.values.selectedItems()}

    def _column_chosen(self) -> None:
        for edit in (self.find, self.low, self.high):
            edit.blockSignals(True)
            edit.clear()
            edit.blockSignals(False)
        self._load_values()

    def _load_values(self, keep: set | None = None) -> None:
        dataset, steps = self._source()
        column = self.column.currentText()
        self._wanted += 1
        wanted = self._wanted
        self.values.clear()
        self.note.setText("")
        if dataset is None or not column:
            self.range.hide()
            return
        frame = dataset.lazy(steps)
        show = self.host.contributions("column_format").get(column, _text)
        by_rows, descending = self._by_rows, self._descending
        needle = self.find.text().strip().lower()

        def work():
            count = "count" if column != "count" else "rows"
            groups = frame.group_by(column).agg(pl.len().alias(count)).collect()
            repeated = bool(groups.height) and groups[count].max() > 1
            dtype = groups.schema[column]
            ends = None  # (lowest, highest) where a range makes sense
            if (dtype.is_numeric() or dtype.is_temporal()) and groups[column].drop_nulls().len():
                ends = groups[column].min(), groups[column].max()
            if needle:  # as the value is shown, so that 0x1a finds an identifier; spaces do not matter in bytes
                wanted_text = needle.replace(" ", "") if dtype == pl.Binary else needle
                groups = groups.filter(pl.Series(
                    [v is not None and wanted_text in str(show(v)).lower() for v in groups[column]], dtype=pl.Boolean))
            keys = _by_value(column, dtype)
            if by_rows and repeated:
                ordered = groups.sort([pl.col(count), *keys], descending=[descending, *[False] * len(keys)],
                                      nulls_last=True)
            else:
                ordered = groups.sort(keys, descending=descending and not by_rows, nulls_last=True)
            return ordered.head(LIMIT).rows(), groups.height > LIMIT, repeated, ends

        def done(result):
            if wanted != self._wanted:
                return
            rows, cut, repeated, ends = result
            self._show_range(column, ends, show)
            self.values.blockSignals(True)
            items = [QTreeWidgetItem([ALL, ""])]
            for value, count in rows:
                item = QTreeWidgetItem(["null" if value is None else show(value)[:80], f"{count:,}"])
                item.setData(0, VALUE, (_text(value),))
                item.setTextAlignment(1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                item.setForeground(1, QColor(MUTED))
                items.append(item)
            self.values.addTopLevelItems(items)
            self.values.setColumnHidden(1, not repeated)  # every value once: the numbers would say nothing
            for item in items:
                if keep and item.data(0, VALUE) in keep:
                    item.setSelected(True)
            self.values.blockSignals(False)
            if cut:
                self.note.setText(f"Only the first {LIMIT:,} values are listed; find one above.")
            elif needle and not rows:
                self.note.setText("No value matches.")

        self.host.run_in_background(work, done)

    def _show_range(self, column: str, ends, show) -> None:
        self.range.setVisible(ends is not None)
        self._start = None
        if ends is None:
            return
        low, high = ends
        self.low.setPlaceholderText(f"From {show(low)}")
        self.high.setPlaceholderText(f"To {show(high)}")
        hint = "Press Enter to show the rows in this range"
        if column in TIMES and isinstance(low, float):
            self._start = low
            self.low.setPlaceholderText("From, e.g. +10")
            self.high.setPlaceholderText("To, e.g. +20")
            hint += f". +10 means 10 s after the start; the data spans {high - low:,.3f} s"
        for edit in (self.low, self.high):
            edit.setToolTip(hint)

    def _bound(self, edit: QLineEdit) -> str | None:
        text = edit.text().strip()
        if text.startswith("+") and self._start is not None:
            try:
                return repr(self._start + float(text[1:]))
            except ValueError:
                pass  # the action says what is wrong with it
        return text or None

    def _filter_range(self) -> None:
        dataset, steps = self._source()
        if dataset is None:
            return
        self.values.blockSignals(True)
        self.values.clearSelection()
        self.values.blockSignals(False)
        low, high = self._bound(self.low), self._bound(self.high)
        if low is None and high is None:
            if len(dataset.steps) > steps:
                self.host.run_action("undo", {"dataset": dataset.name}, on_done=lambda _r: None)
            return
        self.host.run_action("filter_value", {"dataset": dataset.name, "column": self.column.currentText(),
                                              "low": low, "high": high}, on_done=lambda _r: None)

    def _filter(self) -> None:
        dataset, steps = self._source()
        item = self.values.currentItem()
        if dataset is None or item is None:
            return
        self.low.clear()  # a choice of values takes the place of a range
        self.high.clear()
        chosen = [i.data(0, VALUE) for i in self.values.selectedItems() if i.data(0, VALUE) is not None]
        if item.data(0, VALUE) is None or not chosen:  # "(all rows)", or nothing left selected
            if len(dataset.steps) > steps:
                self.host.run_action("undo", {"dataset": dataset.name}, on_done=lambda _r: None)
            return
        values = [value for value, in chosen if value is not None]
        self.host.run_action("filter_value", {"dataset": dataset.name, "column": self.column.currentText(),
                                              "values": values or None, "nulls": len(values) < len(chosen)},
                             on_done=lambda _r: None)
