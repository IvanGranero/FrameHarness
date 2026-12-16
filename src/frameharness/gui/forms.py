"""One dialog, built from an action's parameters. It is the only way the GUI collects arguments."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFrame, QHBoxLayout, QLabel,
    QLineEdit, QListWidget, QPushButton, QScrollArea, QVBoxLayout, QWidget,
)

from frameharness.core import Action, ActionError, Param

from . import theme
from .widget_behavior import configure_dialog

Getter = Callable[[], Any]  # the field's value, or None when left empty


def _note(text: str) -> QLabel:
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    label.setStyleSheet(f"color: {theme.MUTED};")
    return label


class ActionDialog(QDialog):
    def __init__(self, action: Action, workspace, active: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        configure_dialog(self)
        self.setWindowTitle(action.title)
        self.action = action
        self._workspace = workspace
        self._active = active
        self._columns: list[Callable[[list[str]], None]] = []  # refill column widgets when the dataset changes
        self._source: QComboBox | None = None
        self._getters: dict[str, Getter] = {}
        outer = QVBoxLayout(self)
        outer.addWidget(_note(action.description))
        body = QWidget()
        form = QVBoxLayout(body)
        for param in action.params:
            label = param.name.replace("_", " ").capitalize() + ("" if param.required else " (optional)")
            form.addWidget(QLabel(label))
            if param.description.lower() != param.name.lower():
                form.addWidget(_note(param.description))
            widget, getter = self._field(param)
            widget.setObjectName(param.name)
            form.addWidget(widget)
            self._getters[param.name] = getter
        form.addStretch(1)
        scroll = QScrollArea()
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)
        self.error = _note("")
        self.error.setStyleSheet(f"color: {theme.DANGER};")
        outer.addWidget(self.error)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        outer.addWidget(buttons)
        self.resize(640, 520)
        self._refill()

    def _column_names(self) -> list[str]:
        name = self._source.currentText() if self._source else self._active
        if name not in self._workspace.names():
            return []
        return list(self._workspace.get(name).schema())

    def _refill(self) -> None:
        names = self._column_names()
        for fill in self._columns:
            fill(names)

    def _field(self, param: Param) -> tuple[QWidget, Getter]:
        kind = param.kind
        if kind == "objects":
            return self._records(param)
        if kind == "columns":
            chooser = QListWidget()
            chooser.setSelectionMode(QAbstractItemView.SelectionMode.MultiSelection)
            chooser.setMaximumHeight(140)

            def fill(names, chooser=chooser):
                chooser.clear()
                chooser.addItems(names)

            self._columns.append(fill)
            fill(self._column_names())
            return chooser, lambda: [i.text() for i in chooser.selectedItems()] or None
        if kind in ("dataset", "column", "enum"):
            combo = QComboBox()
            empty = [] if param.required else [""]
            if kind == "enum":
                combo.addItems([*empty, *param.choices])
                if param.default is not None:
                    combo.setCurrentText(str(param.default))
            elif kind == "column":
                def fill(names, combo=combo, empty=empty):
                    combo.clear()
                    combo.addItems([*empty, *names])

                self._columns.append(fill)
                fill(self._column_names())
            else:
                combo.addItems([*empty, *self._workspace.names()])
                if self._active:
                    combo.setCurrentText(self._active)
                if self._source is None:
                    self._source = combo
                    combo.currentTextChanged.connect(lambda _text: self._refill())
            return combo, lambda: combo.currentText() or None
        if kind == "bool":
            box = QCheckBox()
            box.setChecked(bool(param.default))
            return box, box.isChecked
        edit = QLineEdit()
        if param.default is not None:
            edit.setText(str(param.default))
        if kind in ("strings", "scalars"):
            edit.setPlaceholderText("Comma separated")
            return edit, lambda: [v.strip() for v in edit.text().split(",") if v.strip()] or None
        if kind in ("int", "float"):
            convert = int if kind == "int" else float

            def number():
                if not edit.text().strip():
                    return None
                try:
                    return convert(edit.text().strip())
                except ValueError:
                    raise ActionError(f"'{param.name}' must be a number") from None

            return edit, number
        if kind == "path":
            holder = QWidget()
            row = QHBoxLayout(holder)
            row.setContentsMargins(0, 0, 0, 0)
            browse = QPushButton("Browse…")

            def pick():
                writes = "write" in self.action.effects
                ask = QFileDialog.getSaveFileName if writes else QFileDialog.getOpenFileName
                chosen, _ = ask(self, self.action.title, edit.text())
                if chosen:
                    edit.setText(chosen)

            browse.clicked.connect(pick)
            row.addWidget(edit, 1)
            row.addWidget(browse)
            return holder, lambda: edit.text().strip() or None
        return edit, lambda: edit.text() or None

    def _records(self, param: Param) -> tuple[QWidget, Getter]:
        holder = QWidget()
        layout = QVBoxLayout(holder)
        layout.setContentsMargins(0, 0, 0, 0)
        rows: list[dict[str, Getter]] = []

        def add_row() -> None:
            line = QWidget()
            row = QHBoxLayout(line)
            row.setContentsMargins(0, 0, 0, 0)
            getters = {}
            for item in param.fields:
                box = QVBoxLayout()
                box.addWidget(_note(item.name.replace("_", " ")))
                widget, getter = self._field(item)
                widget.setObjectName(item.name)
                widget.setToolTip(item.description)
                box.addWidget(widget)
                row.addLayout(box, 1)
                getters[item.name] = getter
            remove = QPushButton("✕")
            remove.setToolTip("Remove this row")
            row.addWidget(remove)
            rows.append(getters)

            def drop() -> None:
                rows.remove(getters)
                line.hide()

            remove.clicked.connect(drop)
            layout.insertWidget(layout.count() - 1, line)

        more = QPushButton("Add row")
        more.clicked.connect(add_row)
        layout.addWidget(more)
        add_row()

        def value():
            records = []
            for getters in rows:
                record = {name: got for name, get in getters.items() if (got := get()) is not None}
                if record:
                    records.append(record)
            return records or None

        return holder, value

    def values(self) -> dict[str, Any]:
        return {name: value for name, get in self._getters.items() if (value := get()) is not None}

    def _accept(self) -> None:
        try:
            self.values()
        except ActionError as exc:
            self.error.setText(str(exc))
            return
        self.accept()
