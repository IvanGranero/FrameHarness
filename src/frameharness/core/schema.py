"""The JSON schema of an action's arguments, written so that strict function calling accepts it.

PyHarness adapts only the top level to strict mode, so nested records are complete here: every property required,
optional ones nullable, no extra properties."""

from __future__ import annotations

from typing import Any

from .actions import Action, Param

_SIMPLE = {"str": "string", "dataset": "string", "column": "string", "path": "string", "scalar": "string",
           "int": "integer", "float": "number", "bool": "boolean", "enum": "string"}


def _property(param: Param, nested: bool) -> dict[str, Any]:
    nullable = nested and not param.required
    if param.kind == "objects":
        schema: dict[str, Any] = {"type": "array", "items": _object(param.fields)}
    elif param.kind in ("columns", "strings", "scalars"):
        schema = {"type": "array", "items": {"type": "string"}}
    else:
        schema = {"type": _SIMPLE[param.kind]}
    if param.kind == "enum":
        schema["enum"] = [*param.choices, *([] if param.required else [None])]
    if nullable:
        schema["type"] = [schema["type"], "null"]
    schema["description"] = param.description
    return schema


def _object(params: tuple[Param, ...]) -> dict[str, Any]:
    return {"type": "object", "properties": {p.name: _property(p, True) for p in params},
            "required": [p.name for p in params], "additionalProperties": False}


def tool_schema(action: Action) -> dict[str, Any]:
    return {"type": "object", "properties": {p.name: _property(p, False) for p in action.params},
            "required": [p.name for p in action.params if p.required], "additionalProperties": False}
