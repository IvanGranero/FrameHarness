"""What modules register: actions, file readers and writers, panels, prompt text and contributions."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import polars as pl

from .actions import Action


@dataclass(frozen=True)
class Reader:
    """``extensions`` are lower case with the dot, for example ``(".csv", ".csv.gz")``."""

    name: str
    extensions: tuple[str, ...]
    read: Callable[[Path, Mapping[str, Any]], pl.LazyFrame]
    title: str = ""  # as file dialogs list it


@dataclass(frozen=True)
class Writer:
    name: str
    extensions: tuple[str, ...]
    write: Callable[[pl.LazyFrame, Path], None]
    title: str = ""


@dataclass(frozen=True)
class PanelSpec:
    """``factory(host)`` returns a QWidget. It imports its Qt code itself, so scripts never load Qt."""

    id: str
    title: str
    area: Literal["left", "bottom", "tab"]
    factory: Callable[[Any], Any]


@dataclass(frozen=True)
class ToolGroup:
    """Actions the model is offered only when it asks for them, or when a dataset has all of ``columns``."""

    about: str
    actions: tuple[str, ...]
    columns: tuple[str, ...] = ()


@dataclass
class Registry:
    actions: dict[str, Action] = field(default_factory=dict)
    readers: dict[str, Reader] = field(default_factory=dict)
    writers: dict[str, Writer] = field(default_factory=dict)
    panels: dict[str, PanelSpec] = field(default_factory=dict)
    prompts: list[str] = field(default_factory=list)
    contributed: dict[str, dict[str, Any]] = field(default_factory=dict)
    groups: dict[str, "ToolGroup"] = field(default_factory=dict)

    def merge(self, other: "Registry") -> None:
        """All of ``other`` or nothing: a repeated name raises before anything is added."""
        pairs = [("action", self.actions, other.actions), ("reader", self.readers, other.readers),
                 ("writer", self.writers, other.writers), ("panel", self.panels, other.panels)]
        pairs += [(kind, self.contributed.get(kind, {}), items) for kind, items in other.contributed.items()]
        for kind, mine, theirs in pairs:
            repeated = sorted(set(mine) & set(theirs))
            if repeated:
                raise ValueError(f"{kind} already registered: {', '.join(repeated)}")
        for target, source in ((self.actions, other.actions), (self.readers, other.readers),
                               (self.writers, other.writers), (self.panels, other.panels)):
            target.update(source)
        self.prompts += other.prompts
        for name, group in other.groups.items():  # modules may share a group
            old = self.groups.get(name)
            self.groups[name] = group if old is None else ToolGroup(
                old.about, (*old.actions, *group.actions), old.columns or group.columns)
        for kind, items in other.contributed.items():
            self.contributed.setdefault(kind, {}).update(items)
