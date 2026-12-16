"""The GUI extension API: what a module's panel may use. Panels receive a ``PanelHost``."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from PyQt6.QtCore import QObject, pyqtSignal

from .theme import MUTED
from .widget_behavior import configure_status_label, configure_table, fit_table_columns, set_status_text

__all__ = ["MUTED", "PanelHost", "configure_status_label", "configure_table", "fit_table_columns", "set_status_text"]


class PanelHost(QObject):
    """Signals are emitted on the GUI thread."""

    dataset_changed = pyqtSignal()  # the active dataset, or its content, changed
    selection_changed = pyqtSignal(object)  # the selected row as a dict, or None
    result = pyqtSignal(str, object)  # an action finished (by any caller): name, ActionResult

    def __init__(self, window) -> None:
        super().__init__(window)
        self._window = window

    def has_action(self, name: str) -> bool:
        return name in self._window.app.registry.actions

    def run_action(self, name: str, arguments: Mapping[str, Any], *,
                   on_done: Callable[[Any], None] | None = None) -> None:
        self._window.run_action(name, arguments, on_done=on_done)

    def active_dataset(self) -> str:
        return self._window.active_dataset()

    def dataset(self, name: str) -> Any:
        """The dataset object, to read from. Change data only through actions."""
        return self._window.app.workspace.get(name)

    def dataset_names(self) -> list[str]:
        return self._window.app.workspace.names()

    def selected_row(self) -> Mapping[str, Any] | None:
        return self._window.selected_row()

    def contributions(self, kind: str) -> Mapping[str, Any]:
        return self._window.app.registry.contributed.get(kind, {})

    def tasks(self) -> list[str]:
        return self._window.app.tasks()

    def stop_task(self, name: str) -> None:
        self._window.jobs.submit(lambda: self._window.app.stop_task(name))

    def run_in_background(self, work: Callable[[], Any], on_done: Callable[[Any], None]) -> None:
        self._window.jobs.submit(work, on_done, lambda exc: self._window.show_error(str(exc)))

    def show_panel(self, panel_id: str) -> None:
        self._window.show_panel(panel_id)
