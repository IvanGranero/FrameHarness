"""A dataset as a table model that fetches only the rows the view shows, off the GUI thread."""

from __future__ import annotations

from collections import OrderedDict
from typing import Any

from PyQt6.QtCore import QAbstractTableModel, QModelIndex, Qt, pyqtSignal
from PyQt6.QtGui import QColor

from frameharness.core import ascii_text
from frameharness.core import has_ascii

from . import theme

PAGE = 500
KEPT_PAGES = 20
MAX_ROWS = 2**31 - 1
CELL_CHARS = 500
SAMPLE_ROWS = 1000  # looked at to tell whether a bytes column holds any readable character


def view_name(column: str) -> str:
    return "ascii" if column == "data" else f"{column}_ascii"


def cell_text(value: Any, show=None) -> str:
    if value is None:
        return "null"
    if show is not None:
        value = show(value)
    if isinstance(value, bytes):
        value = value[: CELL_CHARS // 2].hex(" ")
    text = str(value)[:CELL_CHARS]
    return text.replace("\n", "⏎")


class DatasetModel(QAbstractTableModel):
    loaded = pyqtSignal()  # the first rows of a new content arrived
    failed = pyqtSignal(str)

    def __init__(self, jobs, parent=None, formats=None) -> None:
        super().__init__(parent)
        self._formats = formats or {}  # column name: how a module wants its whole numbers written
        self._jobs = jobs
        self.dataset = None
        self._columns: list[tuple[str, str]] = []
        self._view: list[tuple[int, bool]] = []  # per shown column: (dataset column, whether shown as ASCII)
        self._readable: set[str] = set()
        self._chosen: dict[tuple[str, str], bool] = {}  # (dataset, column): the user's choice to show ASCII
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
            self._replace([], 0, 0, set())
            return

        def work():
            schema = dataset.schema()
            columns = [(name, str(dtype)) for name, dtype in schema.items()]
            readable = {name for name, dtype in schema.items() if str(dtype) == "Binary"}
            if readable:
                sample = dataset.page(0, SAMPLE_ROWS)
                for name in list(readable):
                    values = sample[name].drop_nulls()
                    if values.len() and not any(has_ascii(value) for value in values):
                        readable.discard(name)  # nothing but unprintable bytes: a column of dots helps nobody
            return columns, dataset.row_count(), dataset.source_rows(), readable

        def done(result):
            if generation == self._generation:
                self._replace(*result)

        self._jobs.submit(work, done, lambda exc: self.failed.emit(str(exc)))

    def _lay_out(self) -> None:
        names = {name for name, _ in self._columns}
        self._view = []
        for index, (name, dtype) in enumerate(self._columns):
            self._view.append((index, False))
            if (dtype == "Binary" and view_name(name) not in names
                    and self._chosen.get((self.dataset.name, name), name in self._readable)):
                self._view.append((index, True))

    def copier(self, sections):
        """``text_of(row values, section)``: a cell as it is shown, but whole, for copying."""
        shown = {}
        for section in sections:
            index, as_ascii = self._view[section]
            name, dtype = self._columns[index]
            show = self._formats.get(name) if dtype.startswith(("Int", "UInt")) else None
            shown[section] = index, as_ascii, show

        def text_of(values, section) -> str:
            index, as_ascii, show = shown[section]
            value = values[index]
            if value is None:
                return ""
            if isinstance(value, bytes):
                return ascii_text(value) if as_ascii else value.hex(" ")
            text = str(show(value) if show else value)
            return text.replace("\t", " ").replace("\r", " ").replace("\n", " ")

        return text_of

    def column_at(self, section: int) -> tuple[str, str, bool] | None:
        """(dataset column, type, whether it is the ASCII view of it) shown in ``section``."""
        if not 0 <= section < len(self._view):
            return None
        index, as_ascii = self._view[section]
        return (*self._columns[index], as_ascii)

    def source_column_count(self) -> int:
        return len(self._columns)

    def shows_ascii(self, column: str) -> bool:
        return any(as_ascii and self._columns[index][0] == column for index, as_ascii in self._view)

    def show_ascii(self, column: str, shown: bool) -> None:
        self.beginResetModel()
        self._chosen[self.dataset.name, column] = shown
        self._lay_out()
        self.endResetModel()

    def _replace(self, columns, rows, source_rows, readable) -> None:
        self.beginResetModel()
        self.source_rows = source_rows
        self._columns, self._rows = columns, min(rows, MAX_ROWS)
        self._readable = readable
        self._lay_out()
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
                self.dataChanged.emit(self.index(number * PAGE, 0), self.index(last, len(self._view) - 1))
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
        return 0 if parent.isValid() else len(self._view)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if role not in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ForegroundRole):
            return None
        row = self._row(index.row())
        column, as_ascii = self._view[index.column()]
        if role == Qt.ItemDataRole.ForegroundRole:
            return QColor(theme.MUTED) if as_ascii or row is None or row[column] is None else None
        if row is None:
            return "…"
        value = row[column]
        if as_ascii and value is not None:
            return ascii_text(value[:CELL_CHARS])
        name, dtype = self._columns[column]
        return cell_text(value, self._formats.get(name) if dtype.startswith(("Int", "UInt")) else None)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and section < len(self._view):
            name, dtype, as_ascii = self.column_at(section)
            if role == Qt.ItemDataRole.DisplayRole:
                return view_name(name) if as_ascii else name
            if role == Qt.ItemDataRole.ToolTipRole:
                return f"{name} as ASCII (a view, not a column of the data)" if as_ascii else f"{name}: {dtype}"
        elif orientation == Qt.Orientation.Vertical and role == Qt.ItemDataRole.DisplayRole:
            return str(section + 1)
        return None
