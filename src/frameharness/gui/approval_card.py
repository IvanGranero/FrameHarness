"""Approval requests as cards above the chat input (from CodeAnalyzer). Every text is plain text: it can come from a
model."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget

from . import theme

DETAIL_CHARS = 100_000  # what is approved is shown whole; the box scrolls


@dataclass(frozen=True)
class ApprovalRequest:
    token: str
    title: str
    detail: str
    allow_label: str = "Allow once"
    warning: bool = False  # drawn in red: what is asked has no sandbox around it


class ApprovalCard(QFrame):
    def __init__(self, request: ApprovalRequest, answer: Callable[[str, bool], None],
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.request = request
        self.setObjectName("approvalCard")
        self.setProperty("warning", request.warning)
        self.setStyleSheet(theme.CARD_STYLESHEET)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        title = QLabel(request.title)
        title.setTextFormat(Qt.TextFormat.PlainText)
        title.setWordWrap(True)
        layout.addWidget(title)
        shown = request.detail[:DETAIL_CHARS]
        detail = QPlainTextEdit()
        detail.setReadOnly(True)
        detail.setPlainText(shown + ("\n… (truncated)" if len(request.detail) > DETAIL_CHARS else ""))
        lines = min(max(shown.count("\n") + 1, len(shown) // 50 + 1), 8)
        detail.setFixedHeight(detail.fontMetrics().lineSpacing() * lines + 16)
        detail.setAccessibleName("What is being approved")
        layout.addWidget(detail)
        buttons = QHBoxLayout()
        for label, allowed in ((request.allow_label, True), ("Deny", False)):
            button = QPushButton(label)
            button.setObjectName("approval_allow" if allowed else "approval_deny")
            button.setAccessibleName(f"{label}: {request.title}")
            button.setStyleSheet(theme.BUTTON_STYLESHEET)
            button.clicked.connect(lambda _checked=False, value=allowed: answer(request.token, value))
            buttons.addWidget(button)
        buttons.addStretch(1)
        layout.addLayout(buttons)


class ApprovalCards(QWidget):
    """The pending cards, oldest first."""

    def __init__(self, answer: Callable[[str, bool], None], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._answer = answer
        self.cards: dict[str, ApprovalCard] = {}
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self.hide()

    def add(self, request: ApprovalRequest) -> None:
        card = ApprovalCard(request, self._answer, self)
        self.cards[request.token] = card
        self._layout.addWidget(card)
        self.show()

    def close_request(self, token: str) -> None:
        card = self.cards.pop(token, None)
        if card is None:
            return
        self._layout.removeWidget(card)
        card.hide()
        card.deleteLater()
        self.setVisible(bool(self.cards))
