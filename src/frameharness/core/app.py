"""The application without any user interface: workspace, registry, modules and the one way to run an action."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

from .actions import ActionResult, validate_arguments
from .builtin import register as register_builtin
from .datasets import CallState, Workspace, call_state
from .errors import ActionError, Cancelled
from .modules import ModuleAPI, discover, load_modules
from .registries import Registry
from .settings import CoreSettings

logger = logging.getLogger(__name__)
Origin = Literal["user", "model", "script"]


@dataclass(frozen=True)
class Event:
    """``kind`` is ``action``, ``datasets``, ``rows``, ``progress`` or ``tasks``. Listeners are called on whatever
    thread did the work."""

    kind: str
    data: Mapping[str, Any] = field(default_factory=dict)


class ActionContext:
    """What a handler may use."""

    def __init__(self, app: "App", origin: Origin, cancel: threading.Event | None,
                 allow: frozenset[str] = frozenset()) -> None:
        self.app = app
        self.origin = origin
        self._cancel = cancel
        self.workspace = app.workspace
        self.allow = allow  # what the caller grants beyond the default, by name (see ``App.run``)

    @property
    def readers(self) -> Mapping[str, Any]:
        return self.app.registry.readers

    @property
    def writers(self) -> Mapping[str, Any]:
        return self.app.registry.writers

    @property
    def settings(self) -> CoreSettings:
        return self.app.settings

    def contributions(self, kind: str) -> Mapping[str, Any]:
        return self.app.registry.contributed.get(kind, {})

    def check_cancelled(self) -> None:
        if self._cancel is not None and self._cancel.is_set():
            raise Cancelled("Stopped by the user")

    def run(self, name: str, arguments: Mapping[str, Any]) -> ActionResult:
        """Run another action as part of this one."""
        return self.app._invoke(name, arguments, self)

    def progress(self, message: str, done: int = 0, total: int = 0) -> None:
        self.check_cancelled()
        self.app.emit("progress", message=message, done=done, total=total)

    def spawn(self, name: str, target: Callable[[threading.Event], None]) -> None:
        """Run ``target(stop)`` in the background until it returns or ``App.stop_task`` sets ``stop``."""
        self.app._spawn(name, target)


class App:
    def __init__(self, *, settings: CoreSettings | None = None, entry_points: Iterable[Any] | None = None) -> None:
        self.settings = settings or CoreSettings()
        self.workspace = Workspace()
        self.registry = Registry()
        api = ModuleAPI()
        register_builtin(api, self)
        self.registry.merge(api.registry)
        points = discover() if entry_points is None else list(entry_points)
        self.module_names = [point.name for point in points]
        self.failures = load_modules(self.registry, points, self.settings.disabled_modules)
        self.log: list[tuple[str, dict[str, Any]]] = []
        self._listeners: list[Callable[[Event], None]] = []
        self._tasks: dict[str, tuple[threading.Thread, threading.Event]] = {}
        self._lock = threading.RLock()
        self.workspace.on_change = lambda kind, data: self.emit(kind, **data)

    def subscribe(self, listener: Callable[[Event], None]) -> Callable[[], None]:
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener) if listener in self._listeners else None

    def emit(self, kind: str, **data: Any) -> None:
        for listener in list(self._listeners):
            try:
                listener(Event(kind, data))
            except Exception:  # noqa: BLE001 - a broken listener must not fail the work it hears about
                logger.exception("Event listener failed")

    def run(self, name: str, arguments: Mapping[str, Any] | None = None, *, origin: Origin = "script",
            cancel: threading.Event | None = None, allow: Iterable[str] = (), log: bool = True,
            changes: list[tuple[str, str]] | None = None) -> ActionResult:
        """``allow`` names what the caller grants this one call, for an action that asks for it in ``ctx.allow``; a
        caller that asks the user first is the only one to pass it. ``log=False`` keeps the call out of the
        script the history exports, for work that is not part of the user's steps. ``changes``, if given, is filled
        with ``(kind, dataset)`` for everything this call added, changed, renamed or removed (also when it fails)."""
        context = ActionContext(self, origin, cancel, frozenset(allow))
        state = CallState(context.check_cancelled)
        token = call_state.set(state)
        try:
            context.check_cancelled()
            validated: dict[str, Any] = {}
            result = self._invoke(name, arguments or {}, context, validated)
        finally:
            call_state.reset(token)
            if changes is not None:
                changes.extend(state.touched)
        if state.changed and log:
            with self._lock:
                self.log.append((name, validated))
        self.emit("action", name=name, origin=origin, result=result)
        return result

    def _invoke(self, name: str, arguments: Mapping[str, Any], context: ActionContext,
                validated: dict[str, Any] | None = None) -> ActionResult:
        action = self.registry.actions.get(name)
        if action is None:
            raise ActionError(f"There is no action '{name}'")
        checked = validate_arguments(action, arguments, self.workspace)
        if validated is not None:
            validated.update(checked)
        return action.handler(context, **checked)

    # -- background tasks --------------------------------------------------

    def _spawn(self, name: str, target: Callable[[threading.Event], None]) -> None:
        stop = threading.Event()

        def work() -> None:
            error = ""
            try:
                target(stop)
            except Exception as exc:  # noqa: BLE001 - shown to the user
                logger.exception("Task %s failed", name)
                error = f"{type(exc).__name__}: {exc}"
            finally:
                with self._lock:
                    self._tasks.pop(name, None)
                self.emit("tasks", finished=name, error=error)

        thread = threading.Thread(target=work, name=f"frameharness-{name}", daemon=True)
        with self._lock:
            if name in self._tasks:
                raise ActionError(f"'{name}' is already running")
            self._tasks[name] = (thread, stop)
            thread.start()
        self.emit("tasks", started=name)

    def tasks(self) -> list[str]:
        with self._lock:
            return list(self._tasks)

    def stop_task(self, name: str, timeout: float = 10.0) -> None:
        with self._lock:
            task = self._tasks.get(name)
        if task:
            task[1].set()
            task[0].join(timeout)

    def close(self) -> None:
        for name in self.tasks():
            self.stop_task(name)
