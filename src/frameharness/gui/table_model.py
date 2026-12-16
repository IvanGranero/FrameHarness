"""A dataset as a table model that fetches only the rows the view shows, off the GUI thread."""

from __future__ import annotations

from collections import OrderedDict
from typing import Any

from PyQt6.QtCore import QAbstractTableModel, QModelIndex, Qt, pyqtSignal
from PyQt6.QtGui import QColor

from . import theme

PAGE = 500
KEPT_PAGES = 20
MAX_ROWS = 2**31 - 1
CELL_CHARS = 500


def cell_text(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bytes):
        value = value[: CELL_CHARS // 2].hex(" ")
    text = str(value)[:CELL_CHARS]
    return text.replace("\n", "⏎")


class DatasetModel(QAbstractTableModel):
    loaded = pyqtSignal()  # the first rows of a new content arrived
    failed = pyqtSignal(str)

    def __init__(self, jobs, parent=None) -> None:
        super().__init__(parent)
        self._jobs = jobs
        self.dataset = None
        self._columns: list[tuple[str, str]] = []
        self._rows = 0
        self.source_rows = 0
        self._pages: OrderedDict[int, list[tuple]] = OrderedDict()
        self._asked: set[int] = set()
        self._generation = 0
        self.fetched: list[int] = []  # page numbers fetched, newest last

    def set_dataset(self, dataset) -> None:
        self.dataset = dataset
        self.refresh()

    def refresh(self) -> None:
        self._generation += 1
        generation, dataset = self._generation, self.dataset
        if dataset is None:
            self._replace([], 0, 0)
            return

        def work():
            schema = dataset.schema()
            columns = [(name, str(dtype)) for name, dtype in schema.items()]
            return columns, dataset.row_count(), dataset.source_rows()

        def done(result):
            if generation == self._generation:
                self._replace(*result)

        self._jobs.submit(work, done, lambda exc: self.failed.emit(str(exc)))

    def _replace(self, columns, rows, source_rows) -> None:
        self.beginResetModel()
        self.source_rows = source_rows
        self._columns, self._rows = columns, min(rows, MAX_ROWS)
        self._pages.clear()
        self._asked.clear()
        self.endResetModel()
        if not rows:
            self.loaded.emit()
        else:
            self._fetch(0, first=True)

    def rows_appended(self, appended: int, dropped: int) -> None:
        """New rows of a streamed dataset without steps: insert and remove instead of resetting."""
        self._generation += 1
        self._asked.clear()
        dropped = min(dropped, self._rows)
        if dropped:
            self.beginRemoveRows(QModelIndex(), 0, dropped - 1)
            self._rows -= dropped
            self._pages.clear()
            self.endRemoveRows()
        total = min(self.dataset.row_count(), MAX_ROWS)
        self.source_rows = self.dataset.source_rows()
        if total > self._rows:
            self.beginInsertRows(QModelIndex(), self._rows, total - 1)
            self._pages.pop(self._rows // PAGE, None)
            self._rows = total
            self.endInsertRows()

    def _fetch(self, number: int, first: bool = False) -> None:
        if number in self._asked or self.dataset is None:
            return
        self._asked.add(number)
        self.fetched.append(number)
        generation, dataset = self._generation, self.dataset

        def done(rows):
            if generation != self._generation:
                return
            self._asked.discard(number)
            self._pages[number] = rows
            while len(self._pages) > KEPT_PAGES:
                self._pages.popitem(last=False)
            last = min((number + 1) * PAGE, self._rows) - 1
            if last >= number * PAGE and self._columns:
                self.dataChanged.emit(self.index(number * PAGE, 0), self.index(last, len(self._columns) - 1))
            if first:
                self.loaded.emit()

        def failed(exc):
            self.failed.emit(str(exc))

        self._jobs.submit(lambda: dataset.page(number * PAGE, PAGE).rows(), done, failed)

    def _row(self, row: int) -> tuple | None:
        number = row // PAGE
        page = self._pages.get(number)
        if page is None:
            self._fetch(number)
            return None
        self._pages.move_to_end(number)
        offset = row % PAGE
        return page[offset] if offset < len(page) else None

    def row_values(self, row: int) -> dict[str, Any] | None:
        values = self._row(row) if 0 <= row < self._rows else None
        return None if values is None else dict(zip((name for name, _ in self._columns), values))

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else self._rows

    def columnCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._columns)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if role not in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ForegroundRole):
            return None
        row = self._row(index.row())
        if role == Qt.ItemDataRole.ForegroundRole:
            return QColor(theme.MUTED) if row is None or row[index.column()] is None else None
        return "…" if row is None else cell_text(row[index.column()])

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and section < len(self._columns):
            name, dtype = self._columns[section]
            if role == Qt.ItemDataRole.DisplayRole:
                return name
            if role == Qt.ItemDataRole.ToolTipRole:
                return f"{name}: {dtype}"
        elif orientation == Qt.Orientation.Vertical and role == Qt.ItemDataRole.DisplayRole:
            return str(section + 1)
        return None
