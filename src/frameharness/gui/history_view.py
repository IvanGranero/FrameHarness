"""The steps of the active dataset, with undo and redo."""

from __future__ import annotations

from PyQt6.QtWidgets import QHBoxLayout, QListWidget, QPushButton, QVBoxLayout, QWidget


def describe(step) -> str:
    shown = ", ".join(f"{k}={v!r}" for k, v in step.arguments.items() if v is not None)
    return f"{step.action}({shown})"


class HistoryView(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        self.steps = QListWidget()
        self.undo = QPushButton("Undo")
        self.redo = QPushButton("Redo")
        row = QHBoxLayout()
        row.addWidget(self.undo)
        row.addWidget(self.redo)
        row.addStretch(1)
        layout.addWidget(self.steps, 1)
        layout.addLayout(row)
        self.show_dataset(None)

    def show_dataset(self, dataset) -> None:
        self.steps.clear()
        if dataset is not None:
            self.steps.addItem("Loaded")
            self.steps.addItems([describe(step) for step in dataset.steps])
            self.steps.setCurrentRow(self.steps.count() - 1)
        self.undo.setEnabled(dataset is not None and bool(dataset.steps))
        self.redo.setEnabled(dataset is not None and bool(dataset.redo))
