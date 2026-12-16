"""Copy the selected cells as tab-separated text, which pastes into a spreadsheet as cells."""

from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QAction, QKeySequence
from PyQt6.QtWidgets import QApplication

MAX_ROWS = 100_000


def configure_copy(window) -> None:
    """Ctrl+C and the right-click menu of the dataset table."""
    for title, keys, headers in (("Copy", QKeySequence.StandardKey.Copy, False),
                                 ("Copy with headers", QKeySequence("Ctrl+Shift+C"), True)):
        action = QAction(title, window.table)
        action.setShortcut(keys)
        action.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)
        action.triggered.connect(lambda _checked=False, h=headers: copy_selection(window, headers=h))
        window.table.addAction(action)
    window.table.setContextMenuPolicy(Qt.ContextMenuPolicy.ActionsContextMenu)


def copy_selection(window, *, headers: bool = False) -> None:
    model = window.model
    ranges = [(r.top(), r.bottom(), r.left(), r.right()) for r in window.table.selectionModel().selection()]
    if not ranges or model.dataset is None:
        return
    rows = sorted({row for top, bottom, _, _ in ranges for row in range(top, min(bottom, top + MAX_ROWS) + 1)})
    if len(rows) > MAX_ROWS:
        window.show_error(f"Select at most {MAX_ROWS:,} rows to copy; export the dataset for more")
        return
    columns = sorted({column for _, _, left, right in ranges for column in range(left, right + 1)})
    text_of = model.copier(columns)  # reads the columns now, on the GUI thread
    names = [str(model.headerData(c, Qt.Orientation.Horizontal)) for c in columns]
    dataset = model.dataset

    def work():
        lines = ["\t".join(names)] if headers else []
        start = 0
        while start < len(rows):  # one read per run of neighbouring rows
            end = start
            while end + 1 < len(rows) and rows[end + 1] == rows[end] + 1:
                end += 1
            for number, values in enumerate(dataset.page(rows[start], end - start + 1).rows(), rows[start]):
                chosen = {c for top, bottom, left, right in ranges if top <= number <= bottom
                          for c in range(left, right + 1)}
                lines.append("\t".join(text_of(values, c) if c in chosen else "" for c in columns))
            start = end + 1
        return "\n".join(lines)

    def done(text):
        QApplication.clipboard().setText(text)
        window.show_message(f"Copied {len(rows):,} row(s)")

    window.jobs.submit(work, done, lambda exc: window.show_error(str(exc)))
