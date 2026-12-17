"""Model, privacy, spending limit, zoom and modules."""

from __future__ import annotations

import os
from pathlib import Path

from keyring.errors import KeyringError
from PyQt6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel,
    QLineEdit, QMessageBox, QPushButton, QSpinBox, QVBoxLayout,
)
from pyharness import load_catalog

from . import theme
from .keys import forget_key, store_key, stored_key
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
        self.models_file = QLineEdit(settings.value("chat/modelsFile", "", type=str))
        self.models_file.setReadOnly(True)
        self.models_file.setAccessibleName("Models file")
        self.choose = QPushButton("Choose…")
        self.clear_file = QPushButton("Clear")
        self.choose.clicked.connect(self._choose_models_file)
        self.clear_file.clicked.connect(lambda: self.set_models_file(""))
        row = QHBoxLayout()
        row.addWidget(self.models_file, 1)
        row.addWidget(self.choose)
        row.addWidget(self.clear_file)
        form.addRow("Models file", row)
        self.inv_model = QComboBox()  # filled with the catalog's models by _list_models
        self.model = QComboBox()
        self.model.setEditable(True)
        self.model.setEnabled("FRAMEHARNESS_MODEL" not in os.environ)
        form.addRow("Model (Provider/model)", self.model)
        self.api_key = QLineEdit()
        self.api_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_key.setAccessibleName("API key")
        self.forget = QCheckBox("Forget the stored key")
        stored = bool(stored_key())
        self.forget.setVisible(stored)
        if "FRAMEHARNESS_API_KEY" in os.environ:
            self.api_key.setEnabled(False)
            self.api_key.setPlaceholderText("Set by FRAMEHARNESS_API_KEY")
        else:
            self.api_key.setPlaceholderText("Stored in the system keyring; type to replace" if stored
                                            else "Kept in the system keyring")
        form.addRow("API key", self.api_key)
        form.addRow("", self.forget)
        if "FRAMEHARNESS_MODELS" in os.environ:
            for widget in (self.choose, self.clear_file):
                widget.setEnabled(False)
            self.models_file.setText(os.environ["FRAMEHARNESS_MODELS"])
        self._list_models(os.environ.get("FRAMEHARNESS_MODEL") or settings.value("chat/model", "", type=str))
        self.send_values = QCheckBox("Send cell values to the model (samples and summaries)")
        self.send_values.setChecked(window.app.settings.send_cell_values)
        form.addRow("Privacy", self.send_values)
        self.max_usd = QDoubleSpinBox()
        self.max_usd.setRange(0, 1000)
        self.max_usd.setDecimals(2)
        self.max_usd.setSpecialValueText("No limit")
        self.max_usd.setValue(settings.value("chat/maxUsd", 0.0, type=float))
        form.addRow("Spending limit per message (USD)", self.max_usd)
        self.inv_calls = QSpinBox()
        self.inv_calls.setRange(1, 500)
        self.inv_calls.setValue(settings.value("investigate/maxCalls", 40, type=int))
        self.inv_minutes = QSpinBox()
        self.inv_minutes.setRange(1, 240)
        self.inv_minutes.setValue(int(settings.value("investigate/minutes", 10.0, type=float)))
        self.inv_usd = QDoubleSpinBox()
        self.inv_usd.setRange(0, 1000)
        self.inv_usd.setDecimals(2)
        self.inv_usd.setSpecialValueText("No limit")
        self.inv_usd.setValue(settings.value("investigate/maxUsd", 1.0, type=float))
        form.addRow("Investigate: model", self.inv_model)
        form.addRow("Investigate: tool calls (at most)", self.inv_calls)
        form.addRow("Investigate: minutes (at most)", self.inv_minutes)
        form.addRow("Investigate: spending limit (USD)", self.inv_usd)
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
        self.resize(620, 520)

    def _choose_models_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Choose a models file", self.models_file.text(),
                                              "Model catalog (*.json);;All files (*)")
        if path:
            self.set_models_file(path)

    def set_models_file(self, path: str) -> None:
        self.models_file.setText(path)
        self._list_models(self.model.currentText())

    def _list_models(self, current: str) -> None:
        """Offer the models of the picked file, or of the one the app would find by itself."""
        from .launcher import models_path

        picked = self.models_file.text()
        path = Path(picked) if picked else models_path(self._window.settings)
        if not picked and str(path) == self._window.settings.value("chat/modelsFile", "", type=str):
            path = None  # just cleared
        try:
            names = list(load_catalog(path)) if path else []
        except ValueError as error:
            self._window.show_error(str(error))
            names = []
        self.model.clear()
        self.model.addItems(names)
        self.model.setCurrentText(current if current in names or not names else names[0])
        keep = (self.inv_model.currentData() if self.inv_model.count()
                else self._window.settings.value("investigate/model", "", type=str))
        self.inv_model.clear()
        self.inv_model.addItem("Same as chat", "")
        for name in names:
            self.inv_model.addItem(name, name)
        self.inv_model.setCurrentIndex(max(self.inv_model.findData(keep), 0))

    def accept(self) -> None:
        window, settings = self._window, self._window.settings
        key = self.api_key.text().strip()
        try:  # first, so that a keyring that cannot be written leaves everything as it was
            if key:
                store_key(key)
            elif self.forget.isChecked():
                forget_key()
        except (KeyringError, OSError) as error:
            QMessageBox.warning(self, "The key was not saved",
                                f"No usable system keyring: {error}\n\nSet FRAMEHARNESS_API_KEY instead.")
            return

        def chat_settings():
            return (settings.value("chat/modelsFile", "", type=str), settings.value("chat/model", "", type=str),
                    window.app.settings.send_cell_values, settings.value("chat/maxUsd", 0.0, type=float))

        before = chat_settings()
        if "FRAMEHARNESS_MODELS" not in os.environ:
            settings.setValue("chat/modelsFile", self.models_file.text())
        if self.model.isEnabled():
            settings.setValue("chat/model", self.model.currentText().strip())
        settings.setValue("privacy/sendCellValues", self.send_values.isChecked())
        settings.setValue("chat/maxUsd", self.max_usd.value())
        settings.setValue("investigate/model", self.inv_model.currentData() or "")
        settings.setValue("investigate/maxCalls", self.inv_calls.value())
        settings.setValue("investigate/minutes", float(self.inv_minutes.value()))
        settings.setValue("investigate/maxUsd", self.inv_usd.value())
        settings.setValue("modules/disabled", [n for n, box in self.modules.items() if not box.isChecked()])
        window.app.settings.send_cell_values = self.send_values.isChecked()
        window.zoom.set_level(int(self.zoom.currentText().rstrip("%")))
        if window.configure_chat and (key or self.forget.isChecked() or chat_settings() != before):
            window.chat.set_agent(*window.configure_chat())
        if window.configure_investigation:
            window.chat.set_investigation(*window.configure_investigation())
        super().accept()
