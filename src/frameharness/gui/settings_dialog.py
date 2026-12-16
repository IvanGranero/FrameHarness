"""Model, privacy, spending limit, zoom and modules."""

from __future__ import annotations

import os

from PyQt6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QLabel, QVBoxLayout,
)

from . import theme
from .widget_behavior import configure_dialog
from .zoom import ZOOM_LEVELS


class SettingsDialog(QDialog):
    def __init__(self, window) -> None:
        super().__init__(window)
        configure_dialog(self)
        self.setWindowTitle("Settings")
        self._window = window
        settings = window.settings
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.model = QComboBox()
        self.model.setEditable(True)
        self.model.addItems(self._catalog_models())
        self.model.setCurrentText(os.environ.get("FRAMEHARNESS_MODEL") or settings.value("chat/model", "", type=str))
        self.model.setEnabled("FRAMEHARNESS_MODEL" not in os.environ)
        form.addRow("Model (Provider/model)", self.model)
        self.send_values = QCheckBox("Send cell values to the model (samples and summaries)")
        self.send_values.setChecked(window.app.settings.send_cell_values)
        form.addRow("Privacy", self.send_values)
        self.max_usd = QDoubleSpinBox()
        self.max_usd.setRange(0, 1000)
        self.max_usd.setDecimals(2)
        self.max_usd.setSpecialValueText("No limit")
        self.max_usd.setValue(settings.value("chat/maxUsd", 0.0, type=float))
        form.addRow("Spending limit per message (USD)", self.max_usd)
        self.zoom = QComboBox()
        self.zoom.addItems([f"{level}%" for level in ZOOM_LEVELS])
        self.zoom.setCurrentText(f"{window.zoom.level}%")
        form.addRow("Zoom", self.zoom)
        layout.addLayout(form)
        layout.addWidget(QLabel("Modules (a change applies after a restart)"))
        disabled = set(settings.value("modules/disabled", [], type=list))
        self.modules = {}
        for name in window.app.module_names:
            box = QCheckBox(name)
            box.setChecked(name not in disabled)
            self.modules[name] = box
            layout.addWidget(box)
        note = QLabel("Modules are ordinary Python and run with your user's permissions.")
        note.setStyleSheet(f"color: {theme.MUTED};")
        note.setWordWrap(True)
        layout.addWidget(note)
        layout.addStretch(1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.resize(560, 420)

    def _catalog_models(self) -> list[str]:
        from pyharness import load_catalog

        from .launcher import models_path

        path = models_path()
        try:
            return list(load_catalog(path)) if path else []
        except ValueError as error:
            self._window.show_error(str(error))
            return []

    def accept(self) -> None:
        window, settings = self._window, self._window.settings
        before = (settings.value("chat/model", "", type=str), window.app.settings.send_cell_values,
                  settings.value("chat/maxUsd", 0.0, type=float))
        if self.model.isEnabled():
            settings.setValue("chat/model", self.model.currentText().strip())
        settings.setValue("privacy/sendCellValues", self.send_values.isChecked())
        settings.setValue("chat/maxUsd", self.max_usd.value())
        settings.setValue("modules/disabled", [n for n, box in self.modules.items() if not box.isChecked()])
        window.app.settings.send_cell_values = self.send_values.isChecked()
        window.zoom.set_level(int(self.zoom.currentText().rstrip("%")))
        after = (settings.value("chat/model", "", type=str), self.send_values.isChecked(), self.max_usd.value())
        if before != after:
            window.chat.new_conversation()
        super().accept()
