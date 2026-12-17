"""The main window: datasets and module panels on the left, chat on the right. It holds no data logic."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from PyQt6.QtCore import QObject, QSettings, Qt, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices, QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QLabel, QMainWindow, QMenu, QMessageBox, QSplitter, QTabBar, QTableView, QTabWidget, QVBoxLayout, QWidget,
)

from frameharness.core import App

from . import theme
from .chat_panel import ChatPanel
from .command_palette import Command, CommandPalette
from .extension import PanelHost
from .file_dialogs import export_dataset, open_files, save_script
from .forms import ActionDialog
from .history_view import HistoryView
from .settings_dialog import SettingsDialog
from .status_bar import StatusBar
from .table_copy import configure_copy
from .table_model import DatasetModel
from .widget_behavior import configure_table, fit_table_columns, set_status_text
from .workers import Jobs
from .zoom import WindowZoom


class _Events(QObject):
    happened = pyqtSignal(object)  # an app Event, delivered on the GUI thread


class MainWindow(QMainWindow):
    def __init__(self, app: App, settings: QSettings, *, make_agent: Callable[..., Any] | None = None,
                 chat_unavailable: str = "Chat is off: no model is configured.",
                 configure_chat: Callable[[], tuple] | None = None,
                 make_investigation: Callable[..., Any] | None = None,
                 configure_investigation: Callable[[], tuple] | None = None) -> None:
        """``configure_chat()`` gives ``(make_agent, why)`` again after the model settings changed, and
        ``configure_investigation()`` gives ``(make_investigation, why)``."""
        super().__init__()
        self.configure_chat = configure_chat
        self.configure_investigation = configure_investigation
        self.app = app
        self.settings = settings
        self.jobs = Jobs(self)
        self.setWindowTitle("FrameHarness")
        self.setStyleSheet(theme.BASE_STYLESHEET + theme.PANEL_STYLESHEET)
        self.resize(1280, 800)
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.setInterval(250)

        self.tabs = QTabBar()
        self.tabs.setExpanding(False)
        self.tabs.setDrawBase(False)
        self.table = QTableView()
        configure_table(self.table)
        self.model = DatasetModel(self.jobs, self, app.registry.contributed.get("column_format"))
        self.table.setModel(self.model)
        center = QWidget()
        column = QVBoxLayout(center)
        column.setContentsMargins(0, 0, 0, 0)
        column.addWidget(self.tabs)
        column.addWidget(self.table, 1)

        self.side = QTabWidget()  # panels of area "left"
        self.bottom = QTabWidget()  # history, then panels of area "bottom" and "tab"
        self.side.hide()
        self.history = HistoryView()
        self.bottom.addTab(self.history, "History")
        self.center_split = QSplitter(Qt.Orientation.Vertical)
        self.center_split.addWidget(center)
        self.center_split.addWidget(self.bottom)
        self.center_split.setStretchFactor(0, 3)
        self.left_split = QSplitter(Qt.Orientation.Horizontal)
        self.left_split.addWidget(self.side)
        self.left_split.addWidget(self.center_split)
        self.left_split.setStretchFactor(1, 4)

        self.chat = ChatPanel(app, make_agent, chat_unavailable, self.active_dataset,
                              make_investigation=make_investigation)
        self.chat.setMinimumWidth(280)
        self.split = QSplitter(Qt.Orientation.Horizontal)
        self.split.addWidget(self.left_split)
        self.split.addWidget(self.chat)
        self.split.setStretchFactor(0, 3)
        self.split.setStretchFactor(1, 1)
        self.split.setSizes([880, 400])
        self.center_split.setSizes([600, 180])
        self.setCentralWidget(self.split)

        self._build_status()
        self._build_menus()

        self.history.undo.clicked.connect(lambda: self.run_action("undo", {"dataset": self.active_dataset()}))
        self.history.redo.clicked.connect(lambda: self.run_action("redo", {"dataset": self.active_dataset()}))

        self.host = PanelHost(self)
        self.panels: dict[str, QWidget] = {}
        self._build_panels()

        self.tabs.currentChanged.connect(lambda _index: self._show_active())
        self.model.loaded.connect(self._loaded)
        self.model.failed.connect(self.show_error)
        self.model.modelReset.connect(self._update_counts)
        self.model.rowsInserted.connect(lambda *_: self._update_counts())
        self.table.selectionModel().currentRowChanged.connect(lambda *_: self._selection_moved())
        self._refresh_timer.timeout.connect(self.model.refresh)
        self._events = _Events(self)
        self._events.happened.connect(self._on_event)
        self._unsubscribe = app.subscribe(self._events.happened.emit)
        self.table.horizontalHeader().sectionClicked.connect(self._sort_by)
        self.table.horizontalHeader().setSectionsClickable("sort_rows" in app.registry.actions)
        configure_copy(self)
        header = self.table.horizontalHeader()
        header.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        header.customContextMenuRequested.connect(self._open_header_menu)
        self._sync_tabs()
        self.zoom = WindowZoom(self, settings)

    def _sort_by(self, section: int) -> None:
        dataset = self.model.dataset
        if dataset is None or "sort_rows" not in self.app.registry.actions:
            return
        column = self.model.column_at(section)[0]
        last = dataset.steps[-1] if dataset.steps and dataset.steps[-1].action == "sort_rows" else None
        descending = bool(last) and last.arguments["keys"] == [{"column": column, "descending": False}]
        self.run_action("sort_rows", {"dataset": dataset.name, "replace_previous": True,
                                      "keys": [{"column": column, "descending": descending}]})

    def header_menu(self, section: int) -> QMenu:
        """What can be done with the bytes, or hex text, of the column at ``section``."""
        menu = QMenu(self)
        found = self.model.column_at(section)
        if found is None:
            return menu
        column, dtype, _ = found
        dataset = self.model.dataset.name
        if dtype == "Binary":
            shown = self.model.shows_ascii(column)
            menu.addAction("Hide ASCII" if shown else "Show ASCII",
                           lambda: self.model.show_ascii(column, not shown))
            if "add_ascii_column" in self.app.registry.actions:
                menu.addAction("Add ASCII as a column",
                               lambda: self.run_action("add_ascii_column", {"dataset": dataset, "column": column}))
        elif dtype == "String" and "cast_column" in self.app.registry.actions:
            menu.addAction("Read as hex", lambda: self.run_action(
                "cast_column", {"dataset": dataset, "column": column, "dtype": "binary_from_hex"}))
        return menu

    def _open_header_menu(self, position) -> None:
        header = self.table.horizontalHeader()
        menu = self.header_menu(header.logicalIndexAt(position))
        if not menu.isEmpty():
            menu.exec(header.mapToGlobal(position))

    # -- building ----------------------------------------------------------

    def _build_status(self) -> None:
        self.status = StatusBar()
        self.message = self.status.message
        self.statusBar().addWidget(self.status, 1)
        self.status.show_failures(self.app.failures)
        self.status.stop.clicked.connect(self.chat.stop)
        self.status.approvals.clicked.connect(self.chat.focus_approval)
        self.status.task_stopped.connect(lambda name: self.jobs.submit(lambda: self.app.stop_task(name)))
        self.chat.spent.connect(self.status.show_cost)
        self.chat.pending_approvals.connect(self.status.show_approvals)
        self.chat.busy_changed.connect(self.status.stop.setEnabled)

    def _build_menus(self) -> None:
        menus: dict[str, QMenu] = {}

        def menu(path: str) -> QMenu:
            if path not in menus:
                parent, _, name = path.rpartition("/")
                menus[path] = (menu(parent) if parent else self.menuBar()).addMenu(name)
            return menus[path]

        menu("File")
        self.menu_actions = {}
        for action in self.app.registry.actions.values():
            if action.menu:
                item = menu(action.menu).addAction(action.title + "…")
                item.triggered.connect(lambda _checked=False, name=action.name: self.open_form(name))
                self.menu_actions[action.name] = item
        menu("File").addSeparator()
        menu("File").addAction("Settings…").triggered.connect(self.open_settings)
        menu("File").addAction("Quit").triggered.connect(self.close)
        menu("View").addAction("Commands…").triggered.connect(self.open_palette)
        for label, step in (("Zoom in", 1), ("Zoom out", -1), ("Reset zoom", 0)):
            menu("View").addAction(label).triggered.connect(lambda _checked=False, s=step: self._zoom(s))
        menu("Help").addAction("User guide").triggered.connect(self._user_guide)
        menu("Help").addAction("About").triggered.connect(self._about)
        for keys, run in (("Ctrl+K", self.open_palette), ("Ctrl+L", self.chat.focus_input), ("Ctrl+,", self.open_settings),
                          ("Ctrl+O", lambda: self._if_action("open_file")), ("Ctrl+Z", lambda: self._history("undo")),
                          ("Ctrl+Shift+Z", lambda: self._history("redo"))):
            QShortcut(QKeySequence(keys), self).activated.connect(run)

    def _if_action(self, name: str) -> None:
        if name in self.app.registry.actions:
            self.open_form(name)

    def _history(self, name: str) -> None:
        dataset = self.model.dataset
        if dataset is not None and (dataset.steps if name == "undo" else dataset.redo):
            self.run_action(name, {"dataset": dataset.name})

    def _zoom(self, step: int) -> None:
        {1: self.zoom.zoom_in, -1: self.zoom.zoom_out, 0: self.zoom.reset}[step]()

    def _user_guide(self) -> None:
        guide = Path(__file__).resolve().parents[3] / "README.md"
        if guide.is_file():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(guide)))
        else:
            self.show_message("The user guide is README.md in the FrameHarness source")

    def commands(self) -> list[Command]:
        """Every menu command, for the palette."""
        found = []
        pending = [a.menu() for a in self.menuBar().actions()]
        while pending:
            menu = pending.pop(0)
            for item in menu.actions():
                if item.menu() is not None:
                    pending.append(item.menu())
                elif not item.isSeparator() and item.text() != "Commands…":
                    found.append(Command(item.text(), item.trigger, available=item.isEnabled()))
        return found

    def open_palette(self) -> None:
        self._palette = CommandPalette(self.commands(), self)
        self._palette.open()

    def open_settings(self) -> None:
        SettingsDialog(self).exec()

    def _build_panels(self) -> None:
        for spec in self.app.registry.panels.values():
            try:
                widget = spec.factory(self.host)
            except Exception as exc:  # noqa: BLE001 - a broken panel must not stop the app
                widget = QLabel(f"This panel failed to load: {type(exc).__name__}: {exc}")
                widget.setWordWrap(True)
                widget.setTextFormat(Qt.TextFormat.PlainText)
            tabs = self.side if spec.area == "left" else self.bottom
            tabs.addTab(widget, spec.title)
            tabs.show()
            self.panels[spec.id] = widget

    def show_panel(self, panel_id: str) -> None:
        widget = self.panels.get(panel_id)
        if widget is None:
            return
        for tabs in (self.side, self.bottom):
            if tabs.indexOf(widget) >= 0:
                tabs.setCurrentWidget(widget)
        spec = self.app.registry.panels.get(panel_id)
        if spec is not None and spec.area == "tab":  # wants room: give it at least half of the height
            table, below = self.center_split.sizes()
            if below < table:
                half = (table + below) // 2
                self.center_split.setSizes([table + below - half, half])

    def _about(self) -> None:
        QMessageBox.about(self, "About FrameHarness",
                          "FrameHarness: work on tables by chat or by clicking.\nSee README.md for the guide.")

    # -- actions -----------------------------------------------------------

    def open_form(self, name: str) -> None:
        dialog_for = {"open_file": open_files, "export_file": export_dataset, "export_script": save_script}.get(name)
        if dialog_for:  # files are chosen in the system's dialogs, not in a form
            dialog_for(self)
            return
        action = self.app.registry.actions[name]
        dialog = ActionDialog(action, self.app.workspace, self.active_dataset(), self)
        if dialog.exec():
            self.run_action(name, dialog.values())

    def run_action(self, name: str, arguments: Mapping[str, Any], *,
                   on_done: Callable[[Any], None] | None = None) -> None:
        def done(result) -> None:
            self.show_message(result.message)
            if on_done:
                on_done(result)
            if result.values is not None and on_done is None:
                self._show_values(result)

        self.jobs.submit(lambda: self.app.run(name, arguments, origin="user"), done,
                         lambda exc: self.show_error(str(exc)))

    def _show_values(self, result) -> None:
        rows = result.values[:200]
        formats = self.app.registry.contributed.get("column_format", {})

        def shown(key, value):
            return formats[key](value) if key in formats and isinstance(value, int) else value

        text = "\n".join("   ".join(f"{k}: {shown(k, v)}" for k, v in row.items()) for row in rows) or "Nothing to show."
        box = QMessageBox(self)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setWindowTitle(result.message)
        box.setText(result.message)
        box.setDetailedText(text)
        box.setWindowModality(Qt.WindowModality.NonModal)
        box.show()

    def show_message(self, text: str, color: str = theme.TEXT) -> None:
        self.message.setStyleSheet(f"color: {color};")
        set_status_text(self.message, text)

    def show_error(self, text: str) -> None:
        self.show_message(text, theme.DANGER)

    # -- datasets ----------------------------------------------------------

    def active_dataset(self) -> str:
        index = self.tabs.currentIndex()
        return self.tabs.tabText(index) if index >= 0 else ""

    def selected_row(self) -> dict[str, Any] | None:
        index = self.table.currentIndex()
        return self.model.row_values(index.row()) if index.isValid() else None

    def _selection_moved(self) -> None:
        self.host.selection_changed.emit(self.selected_row())

    def _sync_tabs(self, select: str = "") -> None:
        wanted = select or self.active_dataset()
        names = self.app.workspace.names()
        self.tabs.blockSignals(True)
        while self.tabs.count():
            self.tabs.removeTab(0)
        for name in names:
            self.tabs.addTab(name)
        if names:
            self.tabs.setCurrentIndex(names.index(wanted) if wanted in names else len(names) - 1)
        self.tabs.blockSignals(False)
        self._show_active()

    def _show_active(self) -> None:
        name = self.active_dataset()
        dataset = self.app.workspace.get(name) if name in self.app.workspace.names() else None
        self.model.set_dataset(dataset)
        self._update_counts()
        self.host.dataset_changed.emit()

    def _loaded(self) -> None:
        fit_table_columns(self.table)
        self._update_counts()

    def _update_counts(self) -> None:
        dataset = self.model.dataset
        self.history.show_dataset(dataset)
        if dataset is None:
            self.status.show_counts(None)
        else:
            self.status.show_counts((self.model.rowCount(), self.model.source_rows, self.model.source_column_count()))

    def _on_event(self, event) -> None:
        data = event.data
        if event.kind == "datasets":
            if "added" in data:
                self._sync_tabs(select=data["added"])
            elif "removed" in data:
                self._sync_tabs()
            elif "renamed" in data:
                self._sync_tabs(select=data["to"] if data["renamed"] == self.active_dataset() else "")
            elif data.get("changed") == self.active_dataset():
                self.model.refresh()
                self.host.dataset_changed.emit()
        elif event.kind == "rows" and data["dataset"] == self.active_dataset() and self.model.dataset:
            if self.model.dataset.steps or not self.model.columnCount():
                if not self._refresh_timer.isActive():
                    self._refresh_timer.start()
            else:
                self.model.rows_appended(data["appended"], data["dropped"])
                self._update_counts()
        elif event.kind == "progress":
            self.show_message(data["message"])
        elif event.kind == "tasks":
            self.status.show_tasks(self.app.tasks())
            if data.get("error"):
                self.show_error(f"{data['finished']}: {data['error']}")
            else:
                running = self.app.tasks()
                self.show_message(f"Running: {', '.join(running)}" if running else "Ready")
        elif event.kind == "action":
            self.host.result.emit(data["name"], data["result"])

    def closeEvent(self, event) -> None:
        self._unsubscribe()
        self.chat.shutdown()
        self.app.close()
        self.jobs.pool.waitForDone(5000)
        super().closeEvent(event)
