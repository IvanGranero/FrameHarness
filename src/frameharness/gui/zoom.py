"""Live scaling of the desktop window's Qt styles and layout dimensions (from CodeAnalyzer)."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from weakref import WeakKeyDictionary

from PyQt6.QtCore import QEvent, QObject, QSettings, Qt
from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtWidgets import QApplication, QFormLayout, QGridLayout, QLayout, QWidget

logger = logging.getLogger(__name__)

_LEVELS = (70, 80, 90, 100, 110, 120, 130, 140, 150)
_DIMENSION = re.compile(r"(?<![\w.#-])(\d+(?:\.\d+)?)(px|pt)\b")
_MAX_WIDGET_SIZE = 16777215


def _scale_stylesheet(stylesheet: str, factor: float) -> str:
    def scale(match: re.Match[str]) -> str:
        value = float(match.group(1)) * factor
        return f"{value:g}{match.group(2)}"

    return _DIMENSION.sub(scale, stylesheet)


def _scale_dimension(value: int, factor: float) -> int:
    if value < 0 or value == _MAX_WIDGET_SIZE:
        return value
    return round(value * factor)


@dataclass
class _StyleState:
    original: str
    applied: str


@dataclass
class _DimensionState:
    original: tuple[int, ...]
    applied: tuple[int, ...]
    factor: float


ZOOM_LEVELS = _LEVELS


class WindowZoom(QObject):
    """Scale a window without reconstructing it or changing its content."""

    def __init__(self, window: QWidget, settings: QSettings) -> None:
        super().__init__(window)
        self._window = window
        self._settings = settings
        self._styles: WeakKeyDictionary[QWidget, _StyleState] = WeakKeyDictionary()
        self._widgets: WeakKeyDictionary[QWidget, _DimensionState] = WeakKeyDictionary()
        self._layouts: WeakKeyDictionary[QLayout, _DimensionState] = WeakKeyDictionary()
        self._applying = False
        raw_level = settings.value("ui/zoomPercent", 100)
        try:
            level = int(raw_level)
            if level not in _LEVELS:
                raise ValueError(f"unsupported zoom level {level}")
        except (TypeError, ValueError):
            logger.warning("Invalid saved UI zoom level %r; using 100%%", raw_level)
            level = 100
        self._level = level
        self._shortcuts: list[QShortcut] = []
        for key, action in (
            ("Ctrl++", self.zoom_in),
            ("Ctrl+=", self.zoom_in),
            ("Ctrl+-", self.zoom_out),
            ("Ctrl+0", self.reset),
        ):
            shortcut = QShortcut(QKeySequence(key), window)
            shortcut.setContext(Qt.ShortcutContext.ApplicationShortcut)
            shortcut.activated.connect(action)
            self._shortcuts.append(shortcut)
        application = QApplication.instance()
        if application is None:
            raise RuntimeError("Window zoom requires a QApplication")
        application.installEventFilter(self)
        self._apply_tree(window)

    @property
    def level(self) -> int:
        return self._level

    def zoom_in(self) -> None:
        self._set_level(_LEVELS[min(_LEVELS.index(self._level) + 1, len(_LEVELS) - 1)])

    def zoom_out(self) -> None:
        self._set_level(_LEVELS[max(_LEVELS.index(self._level) - 1, 0)])

    def reset(self) -> None:
        self._set_level(100)

    def set_level(self, level: int) -> None:
        if level in _LEVELS:
            self._set_level(level)

    def _set_level(self, level: int) -> None:
        if level == self._level:
            return
        self._level = level
        self._apply_tree(self._window)
        self._settings.setValue("ui/zoomPercent", level)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if (
            not self._applying
            and event.type() == QEvent.Type.Show
            and isinstance(watched, QWidget)
            and (watched is self._window or self._window.isAncestorOf(watched))
        ):
            self._apply_tree(watched)
        return False

    @staticmethod
    def _dimensions(
        values: tuple[int, ...], state: _DimensionState | None, factor: float
    ) -> _DimensionState:
        if state is None:
            original = values
        elif values == state.applied:
            original = state.original
        else:
            original = tuple(
                old if current == applied else _scale_dimension(current, 1 / state.factor)
                for current, applied, old in zip(values, state.applied, state.original)
            )
        return _DimensionState(
            original, tuple(_scale_dimension(value, factor) for value in original), factor
        )

    def _apply_tree(self, root: QWidget) -> None:
        self._applying = True
        try:
            factor = self._level / 100
            for widget in [root, *root.findChildren(QWidget)]:
                current = widget.styleSheet()
                state = self._styles.get(widget)
                if state is None:
                    original = current
                elif current == state.applied:
                    original = state.original
                elif state.applied and current.startswith(state.applied):
                    original = state.original + current[len(state.applied):]
                else:
                    original = current
                scaled = _scale_stylesheet(original, factor)
                self._styles[widget] = _StyleState(original, scaled)
                if scaled != current:
                    widget.setStyleSheet(scaled)

                values = (
                    widget.minimumWidth(), widget.minimumHeight(),
                    widget.maximumWidth(), widget.maximumHeight(),
                )
                dimensions = self._dimensions(values, self._widgets.get(widget), factor)
                dimensions.applied = tuple(
                    min(value, _MAX_WIDGET_SIZE) for value in dimensions.applied
                )
                self._widgets[widget] = dimensions
                if dimensions.applied != values:
                    min_width, min_height, max_width, max_height = dimensions.applied
                    widget.setMinimumSize(0, 0)
                    widget.setMaximumSize(max_width, max_height)
                    widget.setMinimumSize(min_width, min_height)

            for layout in root.findChildren(QLayout):
                margins = layout.contentsMargins()
                values = (margins.left(), margins.top(), margins.right(), margins.bottom())
                if isinstance(layout, (QFormLayout, QGridLayout)):
                    values += (layout.horizontalSpacing(), layout.verticalSpacing())
                else:
                    values += (layout.spacing(),)
                dimensions = self._dimensions(values, self._layouts.get(layout), factor)
                self._layouts[layout] = dimensions
                if dimensions.applied != values:
                    left, top, right, bottom, *spacing = dimensions.applied
                    layout.setContentsMargins(left, top, right, bottom)
                    if isinstance(layout, (QFormLayout, QGridLayout)):
                        layout.setHorizontalSpacing(spacing[0])
                        layout.setVerticalSpacing(spacing[1])
                    else:
                        layout.setSpacing(spacing[0])
        finally:
            self._applying = False
