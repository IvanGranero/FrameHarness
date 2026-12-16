"""One action, defined once, used by the chat, the menus and Python scripts."""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, get_args

from .errors import ActionError

Kind = Literal["str", "int", "float", "bool", "scalar", "dataset", "column", "columns", "path", "enum", "strings",
               "scalars", "objects"]
KINDS = frozenset(get_args(Kind))
NAME = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
EFFECTS = frozenset({"read", "write", "exec", "network", "destructive"})


@dataclass(frozen=True)
class Param:
    """One typed argument. ``scalar`` is a single value the model writes as text; ``objects`` is a list of records
    described by ``fields``."""

    name: str
    kind: Kind
    description: str
    required: bool = True
    default: Any = None
    choices: tuple[str, ...] = ()
    fields: tuple["Param", ...] = ()

    def __post_init__(self) -> None:
        if self.kind not in KINDS:
            raise ValueError(f"Param {self.name!r} has unknown kind {self.kind!r}")
        if self.kind == "enum" and not self.choices:
            raise ValueError(f"Param {self.name!r} is an enum without choices")
        if self.kind == "objects" and not self.fields:
            raise ValueError(f"Param {self.name!r} has no fields")


@dataclass(frozen=True)
class Action:
    """``handler(ctx, **arguments)`` returns an ``ActionResult``. ``effects`` are PyHarness effects: anything but
    ``read`` needs the user's approval when the model calls it. ``needs_cell_values`` hides the action from the model
    when cell values may not be sent (its result would put values into column names)."""

    name: str
    title: str
    description: str
    params: tuple[Param, ...]
    handler: Callable[..., "ActionResult"]
    effects: frozenset[str] = frozenset({"read"})
    menu: str = ""
    needs_cell_values: bool = False
    for_model: bool = True  # False: a helper of the window, never offered to the model

    def __post_init__(self) -> None:
        if not NAME.match(self.name):
            raise ValueError(f"Invalid action name {self.name!r}")
        unknown = set(self.effects) - EFFECTS
        if unknown:
            raise ValueError(f"Action {self.name!r} has unknown effects: {', '.join(sorted(unknown))}")
        if len({p.name for p in self.params}) != len(self.params):
            raise ValueError(f"Action {self.name!r} repeats a parameter name")


@dataclass
class ActionResult:
    """``message`` and ``values`` go to the model, ``data`` only to the GUI. A message never quotes cell values."""

    message: str
    dataset: str | None = None
    values: list[dict[str, Any]] | None = None
    data: Mapping[str, Any] | None = field(default=None)


def _is_scalar(value: Any) -> bool:
    return isinstance(value, (str, int, float, bool))


def _check(param: Param, value: Any, where: str, schema: Callable[[], Any]) -> Any:
    kind = param.kind

    def fail(expected: str) -> ActionError:
        return ActionError(f"Argument '{where}' must be {expected}")

    if kind in ("str", "dataset", "column"):
        if not isinstance(value, str) or not value:
            raise fail("a non-empty string")
    elif kind == "path":
        if not isinstance(value, (str, Path)) or not str(value):
            raise fail("a path")
        value = str(value)
    elif kind == "int":
        if not isinstance(value, int) or isinstance(value, bool):
            raise fail("an integer")
    elif kind == "float":
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            raise fail("a number")
    elif kind == "bool":
        if not isinstance(value, bool):
            raise fail("true or false")
    elif kind == "scalar":
        if not _is_scalar(value):
            raise fail("a single value")
    elif kind == "enum":
        if value not in param.choices:
            raise fail("one of " + ", ".join(param.choices))
    elif kind in ("columns", "strings", "scalars"):
        item = _is_scalar if kind == "scalars" else (lambda v: isinstance(v, str))
        if not isinstance(value, (list, tuple)) or not value or not all(item(v) for v in value):
            raise fail("a non-empty list")
        value = list(value)
    elif kind == "objects":
        if not isinstance(value, (list, tuple)) or not value or not all(isinstance(v, Mapping) for v in value):
            raise fail("a non-empty list of records")
        value = [_check_fields(param.fields, item, f"{where}[{i}].", schema) for i, item in enumerate(value)]
    if kind in ("column", "columns"):
        known = schema()
        if known is not None:
            missing = [c for c in ([value] if kind == "column" else value) if c not in known]
            if missing:
                raise ActionError(f"Unknown column(s): {', '.join(missing)}. Columns: {', '.join(known)}")
    return value


def _check_fields(params: tuple[Param, ...], given: Mapping[str, Any], prefix: str,
                  schema: Callable[[], Any]) -> dict[str, Any]:
    unknown = sorted(set(given) - {p.name for p in params})
    if unknown:
        raise ActionError(f"Unknown argument(s): {', '.join(prefix + u for u in unknown)}")
    result = {}
    for param in params:
        value = given.get(param.name)
        if value is None:
            if param.required:
                raise ActionError(f"Missing argument '{prefix}{param.name}'")
            if param.default is not None:
                result[param.name] = param.default
            continue
        result[param.name] = _check(param, value, prefix + param.name, schema)
    return result


def validate_arguments(action: Action, given: Mapping[str, Any], workspace: Any) -> dict[str, Any]:
    """The arguments the handler receives. ``None`` means omitted. ``column`` parameters are checked against the
    action's first ``dataset`` parameter."""
    source = next((p.name for p in action.params if p.kind == "dataset"), None)

    def schema() -> Any:
        name = given.get(source) if source else None
        return workspace.get(name).schema() if name in workspace.names() else None

    result = _check_fields(action.params, given, "", schema)
    for param in action.params:
        if param.kind == "dataset" and param.name in result:
            workspace.get(result[param.name])  # raises for an unknown name
    return result
