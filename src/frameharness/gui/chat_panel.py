"""The chat on the right: transcript, approval cards, input, Send and Stop. Turns run on the chat loop."""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from collections.abc import Callable
from typing import Any

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from frameharness.core.agent import ChatAgent
from frameharness.core.investigate import ENDED, Investigation, detect_sandbox, summary_line
from frameharness.core.sandbox_help import unsandboxed_warning

from . import theme
from .approval_card import ApprovalCards, ApprovalRequest
from .chat_widgets import ChatInput, ChatView
from .investigation import ScriptsDialog
from .loop import CommandLoop

logger = logging.getLogger(__name__)
MAX_QUEUED = 5


class ChatPanel(QFrame):
    _event = pyqtSignal(str, object)
    _asked = pyqtSignal(object)
    _answered = pyqtSignal(str, str)
    _finished = pyqtSignal(str)
    spent = pyqtSignal(float)  # USD of this session so far
    pending_approvals = pyqtSignal(int)
    busy_changed = pyqtSignal(bool)

    def __init__(self, app, make_agent: Callable[..., ChatAgent] | None, unavailable: str,
                 active_dataset: Callable[[], str], parent=None, *,
                 make_investigation: Callable[..., Investigation] | None = None) -> None:
        """``make_agent(approve)`` builds the agent on the chat loop; ``None`` leaves chat off and says why.
        ``make_investigation(ask)`` builds an investigation the same way; ``None`` leaves the button off."""
        super().__init__(parent)
        self.setObjectName("conversationPanel")
        self.app = app
        self._make_agent = make_agent
        self._make_investigation = make_investigation
        self._agent: ChatAgent | None = None
        self._investigation: Investigation | None = None
        self._mode = "chat"  # "investigate" while an investigation runs
        self._finish_pressed = self._cancelled = False
        self._run_error = ""  # how the run itself failed, e.g. the provider
        self._last_scripts: list = []
        self._active = active_dataset
        self.loop = CommandLoop() if make_agent else None
        self._waiting: dict[str, asyncio.Future] = {}
        self._titles: dict[str, str] = {}
        self._queue: list[str] = []
        self.busy = False
        self.total_usd = 0.0
        self._stale = False
        self._answer = ""  # the model's latest words; the answer only if no action follows them
        self._failure = ""  # why the latest action failed, shown if the turn ends without an answer
        self._acted = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)
        self.view = ChatView()
        self.cards = ApprovalCards(self.answer)
        self.queued = QLabel()
        self.queued.setStyleSheet(f"color: {theme.MUTED};")
        self.queued.hide()
        self.input = ChatInput()
        self.input.setPlaceholderText("Ask about the data…")
        self.investigate_button = QPushButton("Investigate")
        self.investigate_button.setObjectName("investigateButton")
        self.investigate_button.setToolTip(
            "Work out an open question: it forms guesses, tests them on your data with queries and scripts, and "
            "reports what held up. It has its own limits (Settings) and never changes your data.")
        self.scripts_button = QPushButton()
        self.scripts_button.setFlat(True)
        self.scripts_button.hide()
        self.send_button = QPushButton("Send")
        self.send_button.setObjectName("sendButton")
        self.stop_button = QPushButton("■ Stop")
        self.stop_button.setObjectName("stopButton")
        self.stop_button.setEnabled(False)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(self.stop_button)
        buttons.addWidget(self.investigate_button)
        buttons.addWidget(self.send_button)
        for widget in (self.view, self.scripts_button, self.cards, self.queued, self.input):
            layout.addWidget(widget, 1 if widget is self.view else 0)
        layout.addLayout(buttons)

        self.input.returnPressed.connect(self.submit)
        self.send_button.clicked.connect(self.submit)
        self.stop_button.clicked.connect(self.stop)
        self.investigate_button.clicked.connect(self.investigate)
        self.scripts_button.clicked.connect(self._show_scripts)
        self._progress_timer = QTimer(self)
        self._progress_timer.setInterval(1000)
        self._progress_timer.timeout.connect(self._tick)
        self._event.connect(self._show_event)
        self._asked.connect(self._show_approval)
        self._answered.connect(self._close_approval)
        self._finished.connect(self._turn_finished)
        self._enable(make_agent is not None)
        if make_agent is None:
            self.view.add_note(unavailable)

    def _enable(self, on: bool) -> None:
        self.input.setEnabled(on)
        self.send_button.setEnabled(on)
        self._refresh_buttons()

    def _refresh_buttons(self) -> None:
        self.investigate_button.setEnabled(self._make_agent is not None and self._make_investigation is not None
                                           and not self.busy)

    def set_investigation(self, make_investigation: Callable[..., Investigation] | None, why: str = "") -> None:
        """New investigation settings; a running investigation keeps the ones it started with."""
        self._make_investigation = make_investigation
        self.investigate_button.setToolTip(self.investigate_button.toolTip().split("\n\n")[0] + (
            f"\n\nNot available: {why}" if why else ""))
        self._refresh_buttons()

    def set_agent(self, make_agent: Callable[..., ChatAgent] | None, unavailable: str) -> None:
        """New model settings, without a restart. A running turn finishes with the old ones."""
        was_on, self._make_agent = self._make_agent is not None, make_agent
        if make_agent is not None and self.loop is None:
            self.loop = CommandLoop()
        self._enable(make_agent is not None)
        if make_agent is None:
            self._queue.clear()
            self._show_queue()
            self.view.add_note(unavailable)
        elif not was_on:
            self.view.add_note("Chat is on.")
        if self.busy:
            self._stale = True
        else:
            self._forget_agent()

    def _forget_agent(self) -> None:
        self._stale = False
        if self._agent is not None:
            self._close_client()
            self._agent = None
            self.view.add_note("Settings changed: a new conversation starts with the next message.")

    def submit(self) -> None:
        text = self.input.text().strip()
        if not text or self.loop is None:
            return
        if self.busy:
            if len(self._queue) >= MAX_QUEUED:
                return
            self._queue.append(text)
            self._show_queue()
        else:
            self._start(text)
        self.input.remember(text)
        self.input.clear()

    def _show_queue(self) -> None:
        self.queued.setText(f"{len(self._queue)} queued: {self._queue[0][:80]}" if self._queue else "")
        self.queued.setVisible(bool(self._queue))

    def _start(self, text: str) -> None:
        self.busy = True
        self.stop_button.setEnabled(True)
        self.busy_changed.emit(True)
        self._refresh_buttons()
        self.view.add_user(text)
        self._answer = self._failure = ""
        self._acted = False
        self.view.show_thinking()
        self.loop.submit(self._turn(text, self._active()))

    def investigate(self) -> None:
        text = self.input.text().strip()
        if not text or self.loop is None or self._make_investigation is None or self.busy:
            return
        self.input.remember(text)
        self.input.clear()
        self._start_investigation(text)

    def _start_investigation(self, text: str) -> None:
        self.busy = True
        self._mode = "investigate"
        self._investigation = None
        self._finish_pressed = self._cancelled = False
        self._run_error = ""
        self._answer = self._failure = ""
        self._acted = False
        self._last_scripts = []
        self.scripts_button.hide()
        self.stop_button.setEnabled(True)
        self.busy_changed.emit(True)
        self._refresh_buttons()
        self.view.add_user(f"Investigate: {text}")
        if not self.app.settings.send_cell_values:
            self.view.add_note("Cell values are not sent to the model, so this investigation cannot run code or see "
                               "samples. Questions about values will mostly end as 'could not determine'.")
        self.view.show_elapsed = False  # the status line carries its own clock
        self.view.show_thinking()
        self.view.update_thinking("Investigating…")
        self._progress_timer.start()
        self.loop.submit(self._investigation_turn(text, self._active()))

    async def _investigation_turn(self, question: str, dataset: str) -> None:
        outcome = ""
        try:
            self._investigation = self._make_investigation(self._ask_code)
            async for event in self._investigation.conduct(question, dataset):
                self._event.emit(event.kind, dict(event.data))
            await self._remember_report(question)
        except asyncio.CancelledError:
            outcome = "cancelled"
        except Exception as exc:  # noqa: BLE001 - shown in the chat
            logger.exception("Investigation failed")
            outcome = f"{type(exc).__name__}: {exc}"
        finally:
            model = getattr(getattr(self._investigation, "session", None), "model", None)
            if model is not None and hasattr(model, "aclose"):
                try:
                    await model.aclose()
                except Exception:  # noqa: BLE001 - the report is already shown
                    logger.exception("Closing the investigation's model client failed")
            self._finished.emit(outcome)

    async def _remember_report(self, question: str) -> None:
        """The chat's conversation gets the report, so that a follow-up question can use it."""
        inv = self._investigation
        if inv is None or not inv.report or self._make_agent is None:
            return
        if self._agent is None:
            self._agent = self._make_agent(self._approve)
        self._agent.session.add_exchange(*inv.record(question))

    async def _ask_code(self, request) -> bool:
        return await self._ask_user(request.title, request.detail,
                                    allow_label="Allow for this investigation" if request.sandboxed else "Run this script",
                                    warning=not request.sandboxed)

    def _tick(self) -> None:
        inv = self._investigation
        if inv is None or self.cards.cards:  # while a card waits, its own message is shown
            return
        line = summary_line(inv.progress, inv.limits, inv.priced)
        self.view.update_thinking(line + (" · writing the report" if self._finish_pressed else ""))

    def _show_scripts(self) -> None:
        ScriptsDialog(self._last_scripts, self).exec()

    async def _turn(self, text: str, dataset: str) -> None:
        outcome = ""
        try:
            if self._agent is None:
                self._agent = self._make_agent(self._approve)
            async for event in self._agent.converse(text, active_dataset=dataset):
                self._event.emit(event.kind, dict(event.data))
        except asyncio.CancelledError:
            outcome = "cancelled"
        except Exception as exc:  # noqa: BLE001 - shown in the chat
            logger.exception("Chat turn failed")
            outcome = f"{type(exc).__name__}: {exc}"
        finally:
            self._finished.emit(outcome)

    async def _approve(self, name: str, arguments) -> bool:
        action = self.app.registry.actions.get(name)
        shown = dict(arguments)
        code = shown.pop("code", None)  # read as code, not as one escaped line
        detail = json.dumps(shown, indent=2, ensure_ascii=False, default=str)
        unsafe = False
        if code is not None:
            sandboxed, reason = detect_sandbox()
            if sandboxed:
                note = "It runs in a sandbox: no network, and only copies of the listed datasets."
            else:
                note, unsafe = unsandboxed_warning(reason), True
            detail = f"{note}\n\n{code}\n\n{detail}"  # what is being agreed to first: the card shows a few lines
        if "path" in arguments and action is not None and "network" in action.effects:
            detail += "\n\nThe contents may then be sent to the model."
        title = "Run this script WITHOUT a sandbox?" if unsafe else f"Allow “{action.title if action else name}”?"
        return await self._ask_user(title, detail, warning=unsafe)

    async def _ask_user(self, title: str, detail: str, *, allow_label: str = "Allow once",
                        warning: bool = False) -> bool:
        token = uuid.uuid4().hex
        future = asyncio.get_running_loop().create_future()
        self._waiting[token] = future
        self._asked.emit(ApprovalRequest(token, title, detail, allow_label, warning))
        allowed = False
        try:
            allowed = await future
            return allowed
        finally:
            self._waiting.pop(token, None)
            self._answered.emit(token, "allowed" if allowed else "denied")

    def answer(self, token: str, allowed: bool) -> None:
        def resolve() -> None:
            future = self._waiting.get(token)
            if future is not None and not future.done():
                future.set_result(allowed)

        self.loop.call_soon_threadsafe(resolve)

    def stop(self) -> None:
        self._queue.clear()
        self._show_queue()
        if self.loop is None:
            return
        if self._mode == "investigate":
            self._stop_investigation()
        elif self._agent is not None:
            self.loop.call_soon_threadsafe(self._agent.stop)

    def _stop_investigation(self) -> None:
        """First press: write the report from what was found. Second press: end without one."""
        inv = self._investigation
        if inv is None:
            return
        for token in list(self._waiting):  # a question that waits would hold the run where Stop cannot reach it
            self.answer(token, False)
        if not self._finish_pressed:
            self._finish_pressed = True
            self.loop.call_soon_threadsafe(inv.finish)
            self.view.add_note("Stopping: the report is written from what was found. Press Stop again to end without it.")
        else:
            self.loop.call_soon_threadsafe(inv.cancel)

    def _show_approval(self, request: ApprovalRequest) -> None:
        self._titles[request.token] = request.title
        self.cards.add(request)
        self.pending_approvals.emit(len(self.cards.cards))
        self.view.update_thinking(f"Waiting for your approval: {request.title}")

    def _close_approval(self, token: str, outcome: str) -> None:
        self.cards.close_request(token)
        self.pending_approvals.emit(len(self.cards.cards))
        # What was allowed or refused stays on record.
        self.view.clear_thinking()
        self.view.add_note(f"{self._titles.pop(token, 'Request')} → {outcome}")
        if self.busy:
            self.view.show_thinking()

    def _show_investigation_event(self, kind: str, data: dict[str, Any]) -> None:
        inv = self._investigation
        if kind == "usage" and inv is not None:
            self.total_usd += inv.cost(data)
            self.spent.emit(self.total_usd)
        if kind in ("tool_start", "tool_end", "usage"):
            self._tick()
        elif kind == "text":
            self._answer = data.get("text", "")
        elif kind == "cancelled":
            self._cancelled = True
        elif kind == "error":
            self._run_error = str(data.get("error", "The investigation failed."))

    def _show_event(self, kind: str, data: dict[str, Any]) -> None:
        if self._mode == "investigate":
            self._show_investigation_event(kind, data)
            return
        # Only the answer stays in the chat: actions, and words said between them, pass through one status line.
        if kind == "tool_start":
            self._answer, self._acted = "", True
            self.view.update_thinking(self._describe(data.get("name", ""), data.get("arguments") or {}))
        elif kind == "tool_end":
            try:
                output = json.loads(data.get("output", ""))
            except ValueError:
                return
            self._failure = str(output.get("error") or "") if isinstance(output, dict) else ""
            if self._failure:
                self.view.update_thinking("That did not work; trying again")
        elif kind == "text":
            self._answer = data.get("text", "")
            self.view.update_thinking(" ".join(self._answer.split())[:120])
        elif kind == "usage" and self._agent is not None:
            self.total_usd += self._agent.cost(data)
            self.spent.emit(self.total_usd)

    def _describe(self, name: str, arguments: dict[str, Any]) -> str:
        """An action in a few words, for the status line."""
        action = self.app.registry.actions.get(name)
        title = action.title if action else name.replace("_", " ").capitalize()
        about = next((arguments[key] for key in ("text", "column", "group", "path", "dataset") if arguments.get(key)), "")
        return f"{title}: {' '.join(str(about).split())[:80]}" if about else title

    def _show_report(self, outcome: str) -> None:
        inv = self._investigation
        if inv is not None and inv.report:
            self.view.add_agent(inv.report)
        if inv is not None:
            if inv.ended_by:
                self.view.add_note(f"The investigation was ended early by {ENDED.get(inv.ended_by, inv.ended_by)}.")
            if inv.problems:
                self.view.add_note("The report is incomplete: it lacks " + "; ".join(inv.problems) + ".")
            if inv.violations:
                self.view.add_note("A call tried to change your data and was refused: " + "; ".join(inv.violations))
            if inv.scratch:
                self.view.add_note("Datasets made during the investigation were removed; the report holds the results.")
            self._last_scripts = list(inv.scripts)
            if self._last_scripts:
                self.scripts_button.setText(f"Scripts run in the last investigation ({len(self._last_scripts)})")
                self.scripts_button.show()
        if self._cancelled or outcome == "cancelled":
            self.view.add_note("Stopped. No report was written.")
        elif outcome or self._run_error:
            self.view.add_error(outcome or self._run_error)
        elif inv is not None and not inv.report:
            self.view.add_note("The investigation ended without a report.")

    def _turn_finished(self, outcome: str) -> None:
        self.view.clear_thinking()
        if self._mode == "investigate":
            self._show_report(outcome)
            self._progress_timer.stop()
            self.view.show_elapsed = True
            self._mode = "chat"
        else:
            if self._answer:
                self.view.add_agent(self._answer)
            elif not outcome and (self._acted or self._failure):
                self.view.add_note(f"No answer was given. The last action failed: {self._failure}" if self._failure
                                   else "Done, without a written answer.")
            if outcome == "cancelled":
                self.view.add_note("Stopped.")
            elif outcome:
                self.view.add_error(outcome)
        self.busy = False
        self.stop_button.setEnabled(False)
        self.busy_changed.emit(False)
        self._refresh_buttons()
        if self._stale:
            self._forget_agent()
        if self._queue:
            text = self._queue.pop(0)
            self._show_queue()
            self._start(text)

    def focus_input(self) -> None:
        self.input.setFocus(Qt.FocusReason.ShortcutFocusReason)

    def focus_approval(self) -> None:
        card = next(iter(self.cards.cards.values()), None)
        if card is not None:
            card.findChild(QPushButton).setFocus(Qt.FocusReason.ShortcutFocusReason)

    def _close_client(self) -> None:
        client = getattr(self._agent.session, "model", None) if self._agent else None
        if client is not None and hasattr(client, "aclose"):
            self.loop.submit(client.aclose()).result(timeout=10)

    def shutdown(self) -> None:
        if self.loop is not None:
            self.stop()
            self._close_client()
            self.loop.close()
            self.loop = None
