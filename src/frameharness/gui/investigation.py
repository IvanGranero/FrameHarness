"""The scripts an investigation ran, for the user to read afterwards."""

from __future__ import annotations

from collections.abc import Sequence

from PyQt6.QtWidgets import QDialog, QDialogButtonBox, QPlainTextEdit, QVBoxLayout

from frameharness.core.investigate import Script

from .widget_behavior import configure_dialog


def scripts_text(scripts: Sequence[Script]) -> str:
    """Plain text: the code comes from a model and is never rendered."""
    parts = []
    for number, script in enumerate(scripts, 1):
        reads = f" (reads {', '.join(script.datasets)})" if script.datasets else ""
        parts.append(f"# --- Script {number}: {script.outcome}{reads} ---\n{script.code}")
    return "\n\n".join(parts)


class ScriptsDialog(QDialog):
    def __init__(self, scripts: Sequence[Script], parent=None) -> None:
        super().__init__(parent)
        configure_dialog(self)
        self.setWindowTitle(f"Scripts run in the investigation ({len(scripts)})")
        layout = QVBoxLayout(self)
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setPlainText(scripts_text(scripts))
        self.text.setAccessibleName("Scripts")
        layout.addWidget(self.text)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.resize(720, 480)
