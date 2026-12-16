"""Shows the latest plot, whoever asked for it (menu or chat)."""

from __future__ import annotations

from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg, NavigationToolbar2QT
from matplotlib.figure import Figure
from PyQt6.QtWidgets import QLabel, QVBoxLayout, QWidget

from frameharness.gui.extension import PanelHost

from .render import DARK, render


class PlotPanel(QWidget):
    def __init__(self, host: PanelHost) -> None:
        super().__init__()
        self.host = host
        self.figure = Figure()
        self.figure.set_facecolor(DARK.surface)
        self.canvas = FigureCanvasQTAgg(self.figure)
        self.canvas.setMinimumHeight(120)
        self.note = QLabel("Use the Plot menu or ask the chat for a chart.")
        self.note.setWordWrap(True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.addWidget(NavigationToolbar2QT(self.canvas, self))  # pan, zoom, values under the pointer, save
        layout.addWidget(self.canvas, 1)
        layout.addWidget(self.note)
        host.result.connect(self._on_result)

    def _on_result(self, action: str, result) -> None:
        if not result.data or "plot" not in result.data:  # "plot", or an action that drew through it
            return
        data = result.data["plot"]
        render(self.figure, data, DARK)
        self.note.setText("; ".join(data.notes).capitalize())
        self.note.setVisible(bool(data.notes))
        self.canvas.draw_idle()
        self.host.show_panel("plot")
