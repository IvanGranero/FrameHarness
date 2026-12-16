"""What the model is shown of a result: schema, counts and a small capped sample, never a whole dataset."""

from __future__ import annotations

import json
from typing import Any

from .actions import ActionResult
from .errors import ActionError
from .settings import CoreSettings

MAX_COLUMNS = 100


def _cell(value: Any, limit: int, cut: list[bool]) -> Any:
    if value is None or isinstance(value, (bool, int, float)):
        return value
    text = value.hex() if isinstance(value, (bytes, bytearray)) else str(value)
    if len(text) > limit:
        cut.append(True)
        return text[:limit] + "…"
    return text


def _records(rows: list[dict[str, Any]], limit: int, cut: list[bool]) -> list[dict[str, Any]]:
    return [{str(k)[:limit]: _cell(v, limit, cut) for k, v in row.items()} for row in rows]


def error_text(exc: BaseException, settings: CoreSettings) -> str:
    """Library errors quote cell values, so without permission to send values only their type is reported."""
    if isinstance(exc, ActionError):
        return str(exc)[:1000]
    if not settings.send_cell_values:
        return f"{type(exc).__name__}: the operation failed (details are hidden because cell values are not sent)"
    return f"{type(exc).__name__}: {exc}"[:1000]


def render(result: ActionResult, workspace: Any, settings: CoreSettings) -> dict[str, Any]:
    send = settings.send_cell_values
    cut: list[bool] = []
    shown: dict[str, Any] = {"message": result.message}
    values: list[dict[str, Any]] = []
    sample: list[dict[str, Any]] = []
    if result.values is not None and send:
        values = _records(result.values[:200], settings.cell_chars, cut)
        shown["values"] = values
        if len(result.values) > 200:
            cut.append(True)
    if result.dataset is not None and result.dataset in workspace.names():
        dataset = workspace.get(result.dataset)
        schema = dataset.schema()
        rows = dataset.row_count()
        shown.update(dataset=result.dataset, rows=rows,
                     schema={name[:settings.cell_chars]: str(dtype)
                             for name, dtype in list(schema.items())[:MAX_COLUMNS]})
        if len(schema) > MAX_COLUMNS:
            cut.append(True)
        if send and result.values is None:
            page = dataset.page(0, settings.sample_rows).select(list(schema)[:MAX_COLUMNS])
            sample = _records(page.to_dicts(), settings.cell_chars, cut)
            shown["sample"] = sample
            if rows > len(sample):
                cut.append(True)
    while len(json.dumps(shown, ensure_ascii=False)) > settings.result_chars and (sample or values):
        (sample or values).pop()
        cut.append(True)
    shown["truncated"] = bool(cut)
    return shown
