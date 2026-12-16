"""The status bar (the look of CodeAnalyzer's): message, row counts, cost, running tasks, approvals and Stop."""

from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QMenu, QMessageBox, QPushButton, QWidget

from . import theme
from .widget_behavior import configure_status_label


def _button(name: str, tip: str, style: str = theme.BUTTON_STYLESHEET) -> QPushButton:
    button = QPushButton()
    button.setObjectName(name)
    button.setToolTip(tip)
    button.setAccessibleName(tip)
    button.setStyleSheet(style)
    return button


class StatusBar(QWidget):
    task_stopped = pyqtSignal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 2, 10, 2)
        layout.setSpacing(12)
        self.message = QLabel()
        self.counts = QLabel()
        self.cost = QLabel()
        self.cost.setToolTip("Model spend since the app started")
        for label in (self.counts, self.cost):
            label.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.message)
        configure_status_label(self.message)
        layout.addWidget(self.counts)
        layout.addWidget(self.cost)
        self.tasks = _button("statusTasks", "Stop a running task", theme.WARNING_BUTTON_STYLESHEET)
        self._task_menu = QMenu(self.tasks)
        self.tasks.setMenu(self._task_menu)
        self.approvals = _button("statusApprovals", "Go to the pending approval", theme.WARNING_BUTTON_STYLESHEET)
        self.failures = _button("moduleFailures", "Modules that failed to load", theme.WARNING_BUTTON_STYLESHEET)
        self.stop = _button("statusStop", "Stop the chat turn")
        self.stop.setText("■ Stop")
        self.stop.setEnabled(False)
        for button in (self.tasks, self.approvals, self.failures, self.stop):
            layout.addWidget(button)
        for button in (self.tasks, self.approvals, self.failures):
            button.hide()
        self._failure_text = ""
        self.failures.clicked.connect(
            lambda: QMessageBox.warning(self, "Modules that failed to load", self._failure_text))

    def show_counts(self, counts: tuple[int, int, int] | None) -> None:
        if counts is None:
            self.counts.setText("No dataset")
            return
        shown, total, columns = counts
        share = f" ({100 * shown / total:.1f}%)" if total else ""
        self.counts.setText(f"Total {total:,} · Showing {shown:,}{share} · {columns} columns")

    def show_cost(self, usd: float) -> None:
        self.cost.setText(f"${usd:,.4f}")

    def show_approvals(self, pending: int) -> None:
        self.approvals.setVisible(pending > 0)
        self.approvals.setText(f"⚑ {pending} approval{'s' if pending != 1 else ''}")

    def show_tasks(self, names: list[str]) -> None:
        self._task_menu.clear()
        for name in names:
            self._task_menu.addAction(f"Stop {name}").triggered.connect(
                lambda _checked=False, task=name: self.task_stopped.emit(task))
        self.tasks.setText(f"● {len(names)} running")
        self.tasks.setVisible(bool(names))

    def show_failures(self, failures) -> None:
        self._failure_text = "\n".join(f"{f.name}: {f.error}" for f in failures)
        self.failures.setText(f"⚠ {len(failures)} module(s) failed")
        self.failures.setToolTip(self._failure_text)
        self.failures.setVisible(bool(failures))
