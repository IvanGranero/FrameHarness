"""Load modules from the entry point group ``frameharness.modules``; the built-in ones load the same way."""

from __future__ import annotations

import logging
from collections.abc import Iterable
from dataclasses import dataclass
from importlib.metadata import EntryPoint, entry_points
from typing import Any

from .actions import Action
from .registries import PanelSpec, Reader, Registry, ToolGroup, Writer

logger = logging.getLogger(__name__)
GROUP = "frameharness.modules"


@dataclass(frozen=True)
class ModuleFailure:
    name: str
    error: str


class ModuleAPI:
    """What a module's ``register(api)`` receives."""

    def __init__(self) -> None:
        self.registry = Registry()

    def _add(self, table: dict[str, Any], key: str, value: Any) -> None:
        if key in table:
            raise ValueError(f"'{key}' is registered twice")
        table[key] = value

    def add_action(self, action: Action) -> None:
        self._add(self.registry.actions, action.name, action)

    def add_reader(self, reader: Reader) -> None:
        self._add(self.registry.readers, reader.name, reader)

    def add_writer(self, writer: Writer) -> None:
        self._add(self.registry.writers, writer.name, writer)

    def add_panel(self, panel: PanelSpec) -> None:
        self._add(self.registry.panels, panel.id, panel)

    def add_group(self, name: str, about: str, actions: Iterable[str], columns: Iterable[str] = ()) -> None:
        """Offer these actions to the model only on request, or when the data has ``columns``. An action in no group
        is always offered."""
        self._add(self.registry.groups, name, ToolGroup(about, tuple(actions), tuple(columns)))

    def add_prompt(self, text: str) -> None:
        self.registry.prompts.append(text)

    def contribute(self, kind: str, name: str, item: Any) -> None:
        """Offer something to another module; the core does not interpret it."""
        self._add(self.registry.contributed.setdefault(kind, {}), name, item)


def discover() -> list[EntryPoint]:
    return sorted(entry_points(group=GROUP), key=lambda e: e.name)


def load_modules(registry: Registry, points: Iterable[Any] | None = None,
                 disabled: Iterable[str] = ()) -> list[ModuleFailure]:
    """A module that cannot be imported or fails in ``register`` adds nothing and is reported."""
    failures = []
    for point in discover() if points is None else points:
        if point.name in set(disabled):
            continue
        try:
            api = ModuleAPI()
            point.load()(api)
            registry.merge(api.registry)
        except Exception as exc:  # noqa: BLE001 - reported to the user; the app still starts
            logger.exception("Module %s failed to load", point.name)
            failures.append(ModuleFailure(point.name, f"{type(exc).__name__}: {exc}"))
    return failures
