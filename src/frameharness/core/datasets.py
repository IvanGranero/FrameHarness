"""Named datasets with a visible history. A loaded frame is never changed: each operation adds a lazy step."""

from __future__ import annotations

import re
import threading
from collections.abc import Callable, Mapping
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any

import polars as pl

from .errors import ActionError

MAX_CACHED_ROWS = 2_000_000
NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")


@dataclass(frozen=True)
class Step:
    action: str
    arguments: Mapping[str, Any]
    apply: Callable[[pl.LazyFrame], pl.LazyFrame]


class CallState:
    """One action call: how to stop it, and what it changed in the workspace: ``touched`` lists ``(kind, dataset)``
    with kind ``added``, ``changed``, ``renamed`` or ``removed``, in order."""

    def __init__(self, check: Callable[[], None]) -> None:
        self.check = check
        self.changed = False
        self.touched: list[tuple[str, str]] = []


call_state: ContextVar[CallState | None] = ContextVar("frameharness_call", default=None)


def _checkpoint() -> None:
    state = call_state.get()
    if state is not None:
        state.check()


def _mark_changed(kind: str, name: str) -> None:
    state = call_state.get()
    if state is not None:
        state.changed = True
        state.touched.append((kind, name))


class Dataset:
    def __init__(self, name: str, base: pl.LazyFrame, *, appendable: bool = False,
                 steps: tuple[Step, ...] = ()) -> None:
        self.name = name
        self.appendable = appendable
        self.steps = steps
        self.redo: tuple[Step, ...] = ()
        self.version = 0
        self._base = base
        self._rows: pl.DataFrame | None = None  # the appended rows of an appendable dataset
        self._cache: tuple[int, pl.DataFrame] | None = None
        self._count: tuple[int, int] | None = None
        self._source: tuple[int, int] | None = None
        self._lock = threading.RLock()

    def _snapshot(self, steps: int | None = None) -> tuple[int, pl.LazyFrame]:
        with self._lock:
            frame = self._base
            for step in self.steps if steps is None else self.steps[:steps]:
                frame = step.apply(frame)
            return self.version, frame

    def lazy(self, steps: int | None = None) -> pl.LazyFrame:
        """The current frame, or with ``steps`` the frame after only the first ``steps`` steps."""
        return self._snapshot(steps)[1]

    def schema(self) -> pl.Schema:
        return self.lazy().collect_schema()

    def row_count(self) -> int:
        with self._lock:
            if self._count and self._count[0] == self.version:
                return self._count[1]
        version, frame = self._snapshot()
        count = frame.select(pl.len()).collect().item()
        with self._lock:
            if version == self.version:
                self._count = (version, count)
        return count

    def source_rows(self) -> int:
        """How many rows there were before any step."""
        with self._lock:
            key = self.version if self.appendable else 0
            if self._source and self._source[0] == key:
                return self._source[1]
        count = self.lazy(0).select(pl.len()).collect().item()
        with self._lock:
            self._source = (key, count)
        return count

    def frame(self) -> pl.DataFrame:
        """The whole current step, collected, and kept when it is small enough."""
        with self._lock:
            if self._cache and self._cache[0] == self.version:
                return self._cache[1]
        version, lazy = self._snapshot()
        frame = lazy.collect()
        self._store(version, frame)
        return frame

    def _store(self, version: int, frame: pl.DataFrame) -> None:
        with self._lock:
            if version == self.version:
                self._count = (version, frame.height)
                if frame.height <= MAX_CACHED_ROWS:
                    self._cache = (version, frame)

    def page(self, offset: int, length: int) -> pl.DataFrame:
        if self.row_count() <= MAX_CACHED_ROWS:
            return self.frame().slice(offset, length)
        return self.lazy().slice(offset, length).collect()

    def _changed(self) -> None:
        self.version += 1
        self._cache = self._count = None


class Workspace:
    """Thread safe: the model's tool calls run in parallel threads."""

    def __init__(self) -> None:
        self._datasets: dict[str, Dataset] = {}
        self._lock = threading.RLock()
        self.on_change: Callable[[str, Mapping[str, Any]], None] = lambda kind, data: None

    def names(self) -> list[str]:
        with self._lock:
            return list(self._datasets)

    def get(self, name: str) -> Dataset:
        with self._lock:
            if name not in self._datasets:
                known = ", ".join(self._datasets) or "none"
                raise ActionError(f"There is no dataset '{name}'. Datasets: {known}")
            return self._datasets[name]

    def _free_name(self, hint: str) -> str:
        base = re.sub(r"\W+", "_", hint, flags=re.ASCII).strip("_")[:56] or "data"
        if base[0].isdigit():
            base = "d_" + base
        name, number = base, 1
        while name in self._datasets:
            number += 1
            name = f"{base}_{number}"
        return name

    def _new_name(self, name: str) -> str:
        if not NAME.match(name):
            raise ActionError("A dataset name has letters, digits and '_' only and does not start with a digit")
        if name in self._datasets:
            raise ActionError(f"A dataset '{name}' already exists; choose a new name")
        return name

    def _emit(self, **data: Any) -> None:
        self.on_change("datasets", data)

    def add(self, name_hint: str, base: pl.LazyFrame, *, appendable: bool = False) -> Dataset:
        base.collect_schema()
        _checkpoint()
        with self._lock:
            dataset = Dataset(self._free_name(name_hint), base, appendable=appendable)
            self._datasets[dataset.name] = dataset
        _mark_changed("added", dataset.name)
        self._emit(added=dataset.name)
        return dataset

    def append(self, name: str, rows: pl.DataFrame, *, max_rows: int) -> int:
        """Add rows to an appendable dataset, keeping at most ``max_rows``. Returns how many old rows were dropped."""
        dataset = self.get(name)
        if not dataset.appendable:
            raise ActionError(f"Dataset '{name}' does not take new rows")
        with dataset._lock:
            if dataset._rows is None:
                dataset._rows = dataset._base.collect()
            merged = pl.concat([dataset._rows, rows], how="vertical_relaxed")
            dropped = max(0, merged.height - max_rows)
            merged = merged.slice(dropped)
            if merged.n_chunks() > 64:
                merged = merged.rechunk()
            dataset._rows = merged
            dataset._base = merged.lazy()
            dataset._changed()
        self.on_change("rows", {"dataset": name, "appended": rows.height, "dropped": dropped})
        return dropped

    def apply(self, name: str, step: Step, *, into: str | None = None) -> Dataset:
        """Add a step to a dataset, or with ``into`` start a new dataset from it. A step that cannot run is not added."""
        while True:
            source = self.get(name)
            if into:
                with self._lock:
                    self._new_name(into)
            version, before = source._snapshot()
            after = step.apply(before)
            after.collect_schema()
            frame = after.collect() if source.row_count() <= MAX_CACHED_ROWS else None
            _checkpoint()
            with self._lock:
                if into:
                    target = Dataset(self._new_name(into), before, steps=(step,))
                    self._datasets[into] = target
                else:
                    if source.version != version:
                        continue  # another call changed it meanwhile
                    target = source
                    with target._lock:
                        target.steps = (*target.steps, step)
                        target.redo = ()
                        target._changed()
                if frame is not None:
                    target._store(target.version, frame)
            _mark_changed("added" if into else "changed", target.name)
            self._emit(**({"added": target.name} if into else {"changed": target.name}))
            return target

    def _move(self, name: str, undo: bool) -> Dataset:
        dataset = self.get(name)
        _checkpoint()
        with dataset._lock:
            if not (dataset.steps if undo else dataset.redo):
                raise ActionError(f"Nothing to {'undo' if undo else 'redo'} in '{name}'")
            if undo:
                dataset.steps, dataset.redo = dataset.steps[:-1], (*dataset.redo, dataset.steps[-1])
            else:
                dataset.steps, dataset.redo = (*dataset.steps, dataset.redo[-1]), dataset.redo[:-1]
            dataset._changed()
        _mark_changed("changed", name)
        self._emit(changed=name)
        return dataset

    def undo(self, name: str) -> Dataset:
        return self._move(name, True)

    def redo(self, name: str) -> Dataset:
        return self._move(name, False)

    def rename(self, name: str, new_name: str) -> Dataset:
        _checkpoint()
        with self._lock:
            dataset = self.get(name)
            self._new_name(new_name)
            self._datasets = {new_name if k == name else k: v for k, v in self._datasets.items()}
            dataset.name = new_name
        _mark_changed("renamed", name)
        self._emit(renamed=name, to=new_name)
        return dataset

    def remove(self, name: str) -> None:
        _checkpoint()
        with self._lock:
            self.get(name)
            del self._datasets[name]
        _mark_changed("removed", name)
        self._emit(removed=name)
