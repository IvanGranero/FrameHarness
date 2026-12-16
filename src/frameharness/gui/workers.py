"""Run work off the GUI thread and deliver the outcome back on it."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PyQt6.QtCore import QCoreApplication, QObject, QThreadPool, pyqtSignal


class Jobs(QObject):
    _deliver = pyqtSignal(object, object)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.pool = QThreadPool(self)
        self.pending = 0
        self._deliver.connect(self._call)

    def submit(self, work: Callable[[], Any], done: Callable[[Any], None] | None = None,
               failed: Callable[[BaseException], None] | None = None) -> None:
        self.pending += 1

        def run() -> None:
            try:
                result = work()
            except BaseException as exc:  # noqa: BLE001 - delivered to the caller
                self._deliver.emit(failed, exc)
            else:
                self._deliver.emit(done, result)

        self.pool.start(run)

    def _call(self, callback: Callable[[Any], None] | None, value: Any) -> None:
        self.pending -= 1
        if callback is not None:
            callback(value)

    def wait_idle(self, rounds: int = 100) -> None:
        """Finish all jobs and what they trigger. For tests and shutdown."""
        for _ in range(rounds):
            self.pool.waitForDone()
            QCoreApplication.processEvents()
            if not self.pending:
                return
