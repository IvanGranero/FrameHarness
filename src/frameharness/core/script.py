"""The history as a Python script that calls the same actions."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any


def render(log: Sequence[tuple[str, Mapping[str, Any]]], streamed: Sequence[str] = ()) -> str:
    lines = ['"""Exported from FrameHarness."""', "", "from frameharness.core import App", "", "app = App()"]
    for name in streamed:
        lines.append(f"# Dataset {name!r} was streamed and cannot be replayed: save it to a file and open that.")
    lines += [f"app.run({name!r}, {dict(arguments)!r})" for name, arguments in log]
    return "\n".join(lines) + "\n"
