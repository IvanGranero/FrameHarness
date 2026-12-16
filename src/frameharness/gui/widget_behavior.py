"""How each kind of widget looks and behaves, once (from CodeAnalyzer, adapted to model-based tables)."""

from __future__ import annotations

from PyQt6.QtCore import QEvent, QObject, Qt
from PyQt6.QtGui import QTextOption
from PyQt6.QtWidgets import (
    QBoxLayout, QDialog, QHeaderView, QLabel, QLayout, QPlainTextEdit, QSizePolicy, QTableView, QTextEdit, QWidget,
)

MAX_FITTED_WIDTH = 420  # a column with long text does not push the others out of view


def configure_table(table: QTableView) -> None:
    header = table.horizontalHeader()
    header.setStretchLastSection(False)
    header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
    header.setResizeContentsPrecision(100)  # rows measured for a column's width
    table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
    table.setSelectionBehavior(QTableView.SelectionBehavior.SelectItems)  # a row number selects the whole row
    table.setHorizontalScrollMode(QTableView.ScrollMode.ScrollPerPixel)
    table.setWordWrap(False)


def _column_names(table: QTableView) -> list[str]:
    model = table.model()
    return [str(model.headerData(i, Qt.Orientation.Horizontal)) for i in range(model.columnCount())]


class _TableFitter(QObject):
    """Keeps columns fitted to content and width: on first show the fit is measured again, and on every resize the spare
    width is shared among the columns the user has not resized by hand."""

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        table = watched if isinstance(watched, QTableView) else watched.parent()
        if isinstance(table, QTableView) and table.model() is not None:
            if event.type() == QEvent.Type.Show and watched is table:
                fit_table_columns(table)
            elif event.type() == QEvent.Type.Resize and watched is table.viewport():
                _share_spare_width(table)
        return False


def _share_spare_width(table: QTableView) -> None:
    content = table.property("columnContentWidths")
    header = table.horizontalHeader()
    count = table.model().columnCount()
    if not content or len(content) != count:
        return
    manual = set(table.property("userResizedColumns") or [])
    free = [c for c in range(count) if c not in manual and not header.isSectionHidden(c)]
    if not free:
        return
    fixed = sum(header.sectionSize(c) for c in range(count) if c in manual and not header.isSectionHidden(c))
    wanted = sum(int(content[c]) for c in free)
    spare = max(0, table.viewport().width() - fixed - wanted)
    table.setProperty("columnFitInProgress", True)
    try:
        for column in free:
            width = int(content[column])
            header.resizeSection(column, width + spare * width // max(wanted, 1))
    finally:
        table.setProperty("columnFitInProgress", False)


def fit_table_columns(table: QTableView) -> None:
    """Measure the loaded rows. Columns resized by hand keep their width while the column names stay the same."""
    if table.property("columnFitter") is None:
        fitter = _TableFitter(table)
        table.installEventFilter(fitter)
        table.viewport().installEventFilter(fitter)

        def remember_user_resize(section: int, _old: int, _new: int) -> None:
            if not table.property("columnFitInProgress") and not table.property("columnsChanging"):
                table.setProperty("userResizedColumns",
                                  sorted(set(table.property("userResizedColumns") or []) | {section}))

        table.horizontalHeader().sectionResized.connect(remember_user_resize)
        table.setProperty("columnFitter", True)
    names = _column_names(table)
    if names != table.property("columnNames"):
        table.setProperty("userResizedColumns", [])
        table.setProperty("columnNames", names)
    manual = set(table.property("userResizedColumns") or [])
    header = table.horizontalHeader()
    widths = []
    table.setProperty("columnFitInProgress", True)
    try:
        for column in range(len(names)):
            if column not in manual:
                table.resizeColumnToContents(column)
                if header.sectionSize(column) > MAX_FITTED_WIDTH:
                    header.resizeSection(column, MAX_FITTED_WIDTH)
            widths.append(header.sectionSize(column))
    finally:
        table.setProperty("columnFitInProgress", False)
    table.setProperty("columnContentWidths", widths)
    _share_spare_width(table)


def configure_text_wrapping(widget: QPlainTextEdit | QTextEdit, *, enabled: bool = True) -> None:
    """Wrap long content in text viewers; retain horizontal scrolling for source."""
    kind = QPlainTextEdit if isinstance(widget, QPlainTextEdit) else QTextEdit
    widget.setLineWrapMode(kind.LineWrapMode.WidgetWidth if enabled else kind.LineWrapMode.NoWrap)
    widget.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere if enabled
                           else QTextOption.WrapMode.WordWrap)
    widget.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff if enabled
                                        else Qt.ScrollBarPolicy.ScrollBarAsNeeded)


def find_layout_with(layout: QLayout, widget: QWidget) -> QLayout | None:
    if layout.indexOf(widget) >= 0:
        return layout
    for index in range(layout.count()):
        nested = layout.itemAt(index).layout()
        if nested is not None:
            found = find_layout_with(nested, widget)
            if found is not None:
                return found
    return None


class _Elider(QObject):
    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.Type.Resize and isinstance(watched, QLabel):
            _show_elided(watched)
        return False


def _show_elided(label: QLabel) -> None:
    full = str(label.property("fullText") or "")
    label.setText(label.fontMetrics().elidedText(full, Qt.TextElideMode.ElideMiddle, max(label.width(), 1)))


def configure_status_label(label: QLabel) -> None:
    """A label whose text changes while the program runs must not decide the width of its page: its size hint ignores
    the text, the text is elided and the tooltip holds all of it. Set the text with ``set_status_text``."""
    label.setSizePolicy(QSizePolicy.Policy.Ignored, label.sizePolicy().verticalPolicy())
    label.setMinimumWidth(0)
    label.setWordWrap(False)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setProperty("fullText", label.text())
    label.installEventFilter(_Elider(label))
    parent = label.parentWidget()
    layout = find_layout_with(parent.layout(), label) if parent is not None and parent.layout() else None
    if isinstance(layout, QBoxLayout):
        layout.setStretchFactor(label, 1)


def set_status_text(label: QLabel, text: str) -> None:
    text = " ".join(text.split())
    label.setProperty("fullText", text)
    label.setToolTip(text if len(text) > 40 else "")
    _show_elided(label)


def configure_dialog(dialog: QDialog) -> None:
    """A dialog the user works in is a window like the main one: it can be maximized and resized."""
    window = Qt.WindowType
    dialog.setWindowFlags(window.Window | window.CustomizeWindowHint | window.WindowTitleHint
                          | window.WindowSystemMenuHint | window.WindowMinMaxButtonsHint | window.WindowCloseButtonHint)
    dialog.setSizeGripEnabled(True)
    dialog.setMaximumSize(16777215, 16777215)
