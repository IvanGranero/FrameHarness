"""Chat presentation widgets: styled transcript and history-aware input (from CodeAnalyzer)."""

from __future__ import annotations

import html
import re
from time import monotonic
from typing import Any

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QKeyEvent, QTextCursor
from PyQt6.QtWidgets import QPlainTextEdit, QTextBrowser, QWidget

from .widget_behavior import configure_text_wrapping
from . import theme

_USER = theme.ACCENT
_AGENT = "#69c98b"
_ACTION = theme.WARNING
_ERROR = theme.DANGER
_MUTED = theme.MUTED
_CODE_BG = "#0f1722"
_FENCE = re.compile(r"^```(\w*)\s*$")
_INLINE_CODE = re.compile(r"`([^`\n]+)`")
_BOLD = re.compile(r"\*\*([^*\n]+)\*\*")
_ITALIC = re.compile(r"(?<![\w*])\*([^*\n]+)\*(?![\w*])")
_BULLET = re.compile(r"^\s*[-*]\s+(.*)$")
_NUMBERED = re.compile(r"^\s*(\d+)[.)]\s+(.*)$")
_HEADING = re.compile(r"^(#{1,4})\s+(.*)$")


def _inline(text: str) -> str:
    text = html.escape(text)
    text = _INLINE_CODE.sub(
        lambda m: f'<span style="font-family:monospace;background-color:{_CODE_BG};color:#e6c07b;">&nbsp;{m.group(1)}&nbsp;</span>',
        text,
    )
    text = _BOLD.sub(r"<b>\1</b>", text)
    return _ITALIC.sub(r"<i>\1</i>", text)


def markdown_to_html(text: str) -> str:
    """Small, dependency-free markdown subset: fences, headings, lists, bold/italic, inline code."""
    out: list[str] = []
    code: list[str] | None = None
    list_kind = ""

    def close_list() -> None:
        nonlocal list_kind
        if list_kind:
            out.append(f"</{list_kind}>")
            list_kind = ""

    for line in text.splitlines():
        if code is not None:
            if _FENCE.match(line.strip()):
                body = html.escape("\n".join(code))
                out.append(
                    f'<table width="100%" cellspacing="0" cellpadding="6"><tr><td bgcolor="{_CODE_BG}">'
                    f'<pre style="margin:0;font-family:monospace;color:#d6deeb;white-space:pre-wrap;">{body}</pre></td></tr></table>'
                )
                code = None
            else:
                code.append(line)
            continue
        if _FENCE.match(line.strip()):
            close_list()
            code = []
            continue
        heading = _HEADING.match(line)
        bullet = _BULLET.match(line)
        numbered = _NUMBERED.match(line)
        if heading:
            close_list()
            out.append(f'<p style="margin:6px 0 2px 0;"><b>{_inline(heading.group(2))}</b></p>')
        elif bullet or numbered:
            kind = "ul" if bullet else "ol"
            if list_kind != kind:
                close_list()
                out.append(f'<{kind} style="margin:2px 0 2px 0;">')
                list_kind = kind
            out.append(f"<li>{_inline((bullet or numbered).group(1 if bullet else 2))}</li>")
        elif not line.strip():
            close_list()
        else:
            close_list()
            out.append(f'<p style="margin:2px 0;">{_inline(line)}</p>')
    if code is not None:  # unterminated fence
        out.append(f'<pre style="font-family:monospace;">{html.escape(chr(10).join(code))}</pre>')
    close_list()
    return "".join(out)


class ChatView(QTextBrowser):
    """Styled transcript that follows new messages unless the user scrolled up."""

    _THINKING = "Working..."

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setOpenLinks(False)
        configure_text_wrapping(self)
        self._thinking_cursor: QTextCursor | None = None
        self._thinking_status = self._THINKING
        self._thinking_started = 0.0
        self.show_elapsed = True  # off when the status line carries its own clock
        self._thinking_timer = QTimer(self)
        self._thinking_timer.setInterval(1000)
        self._thinking_timer.timeout.connect(self._render_thinking)

    def _bottom_aware(self, write: Any, force_scroll: bool = False) -> None:
        bar = self.verticalScrollBar()
        at_bottom = bar.value() >= bar.maximum() - 4
        write()
        if force_scroll or at_bottom:
            bar.setValue(bar.maximum())

    def _message(self, label: str, color: str, body_html: str, force_scroll: bool) -> None:
        self._bottom_aware(
            lambda: self.append(
                f'<div style="margin-top:10px;"><span style="color:{color};font-weight:bold;">{label}</span></div>'
                f"{body_html}"
            ),
            force_scroll,
        )

    def add_user(self, text: str) -> None:
        self._message("You", _USER, f'<p style="margin:2px 0;">{html.escape(text).replace(chr(10), "<br>")}</p>', True)

    def add_agent(self, text: str) -> None:
        self._message("FrameHarness", _AGENT, markdown_to_html(text), False)

    def add_error(self, text: str) -> None:
        self._message("Error", _ERROR, markdown_to_html(text), False)

    def add_action(self, text: str, force_scroll: bool = True) -> None:
        self._message("Action", _ACTION, f'<p style="margin:2px 0;">{html.escape(text)}</p>', force_scroll)

    def add_note(self, text: str) -> None:
        self._bottom_aware(
            lambda: self.append(f'<p style="color:{_MUTED};margin:4px 0;">{html.escape(text)}</p>'), False
        )

    def show_thinking(self) -> None:
        self.clear_thinking()
        self._thinking_status = self._THINKING
        self._thinking_started = monotonic()
        self._bottom_aware(
            lambda: self.append(f'<p style="color:{_MUTED};margin:4px 0;"><i>{self._THINKING}</i></p>'), True
        )
        self._thinking_cursor = QTextCursor(self.document().lastBlock())
        self._thinking_timer.start()

    def update_thinking(self, message: str) -> None:
        if self._thinking_cursor is None:
            return
        self._thinking_status = message
        self._render_thinking()

    def _render_thinking(self) -> None:
        if self._thinking_cursor is None:
            return
        elapsed = int(monotonic() - self._thinking_started)
        message = self._thinking_status
        if elapsed and self.show_elapsed:
            message += f" ({elapsed}s elapsed)"
        cursor = QTextCursor(self._thinking_cursor)

        def write() -> None:
            cursor.movePosition(QTextCursor.MoveOperation.StartOfBlock)
            cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
            cursor.insertHtml(f'<span style="color:{_MUTED};"><i>{html.escape(message)}</i></span>')
            self._thinking_cursor = QTextCursor(cursor.block())

        self._bottom_aware(write)

    def clear_thinking(self) -> None:
        self._thinking_timer.stop()
        cursor = self._thinking_cursor
        self._thinking_cursor = None
        if cursor is None:
            return
        block = cursor.block()
        if block.isValid():
            cursor.select(QTextCursor.SelectionType.BlockUnderCursor)
            cursor.removeSelectedText()
            if block.isValid() and block.text() == "" and block.previous().isValid():
                cursor.deletePreviousChar()

    def clear_chat(self) -> None:
        self.clear_thinking()
        self.clear()


class ChatInput(QPlainTextEdit):
    """Auto-growing prompt box: Enter sends, Shift+Enter inserts a newline, Up/Down recall history."""

    returnPressed = pyqtSignal()
    _MAX_LINES = 6
    _HISTORY_LIMIT = 100

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._history: list[str] = []
        self._position = 0
        self._draft = ""
        self.setTabChangesFocus(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.textChanged.connect(self._resize_to_content)
        self._resize_to_content()

    def text(self) -> str:
        return self.toPlainText()

    def setText(self, text: str) -> None:
        self.setPlainText(text)
        self.moveCursor(QTextCursor.MoveOperation.End)

    def remember(self, text: str) -> None:
        text = text.strip()
        if text and (not self._history or self._history[-1] != text):
            self._history.append(text)
            del self._history[: -self._HISTORY_LIMIT]
        self._position = len(self._history)
        self._draft = ""

    def _resize_to_content(self) -> None:
        # QPlainTextEdit's document layout reports its height in (wrapped) lines
        lines = min(max(int(self.document().size().height()), 1), self._MAX_LINES)
        height = self.fontMetrics().lineSpacing() * lines + 2 * int(self.document().documentMargin()) + 12
        if height != self.height():
            self.setFixedHeight(height)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._resize_to_content()

    def _on_first_visual_line(self, cursor: QTextCursor) -> bool:
        return cursor.block().layout().lineForTextPosition(cursor.positionInBlock()).lineNumber() == 0 \
            and cursor.blockNumber() == 0

    def _on_last_visual_line(self, cursor: QTextCursor) -> bool:
        layout = cursor.block().layout()
        line = layout.lineForTextPosition(cursor.positionInBlock()).lineNumber()
        return line == layout.lineCount() - 1 and cursor.blockNumber() == self.document().blockCount() - 1

    def _recall(self, step: int) -> None:
        if not self._history:
            return
        if self._position == len(self._history):
            self._draft = self.toPlainText()
        target = self._position + step
        if target < 0 or target > len(self._history):
            return
        self._position = target
        self.setText(self._draft if target == len(self._history) else self._history[target])

    def keyPressEvent(self, event: QKeyEvent) -> None:
        key = event.key()
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                self.insertPlainText("\n")
            else:
                self.returnPressed.emit()
            return
        plain = not event.modifiers() & (
            Qt.KeyboardModifier.ShiftModifier | Qt.KeyboardModifier.ControlModifier
            | Qt.KeyboardModifier.AltModifier
        )
        cursor = self.textCursor()
        if plain and key == Qt.Key.Key_Up and not cursor.hasSelection():
            if self._on_first_visual_line(cursor) and cursor.position() == 0 or not self.toPlainText():
                self._recall(-1)
                return
            if self._on_first_visual_line(cursor):
                self.moveCursor(QTextCursor.MoveOperation.Start)
                return
        if plain and key == Qt.Key.Key_Down and not cursor.hasSelection():
            at_end = cursor.position() == len(self.toPlainText())
            if at_end:
                self._recall(1)
                return
            if self._on_last_visual_line(cursor):
                self.moveCursor(QTextCursor.MoveOperation.End)
                return
        super().keyPressEvent(event)
