"""One read-only SQL query over the loaded datasets."""

from __future__ import annotations

import re

import polars as pl

from frameharness.core import Action, ActionError, ActionResult, Param

TOKENS = re.compile(r"""'(?:[^']|'')*'|"(?:[^"]|"")*"|`[^`]*`|--[^\n]*|/\*.*?\*/|;|[^'"`;/-]+|.""", re.DOTALL)


def clean_query(query: str) -> str:
    """The query without comments, if it is exactly one SELECT (or WITH ... SELECT)."""
    parts: list[str] = []
    ended = False
    for token in TOKENS.findall(query):
        if token.startswith("--") or (token.startswith("/*") and token.endswith("*/")):
            token = " "
        elif token in ("'", '"', "`") or query.count("/*") != query.count("*/"):
            raise ActionError("The query has an unclosed quote or comment")
        if token == ";":
            ended = True
            continue
        if ended and token.strip():
            raise ActionError("Only one statement is allowed")
        parts.append(token)
    cleaned = "".join(parts).strip()
    if not re.match(r"\(*\s*(select|with)\b", cleaned, re.IGNORECASE):
        raise ActionError("Only SELECT queries are allowed")
    return cleaned


def sql(ctx, query, into) -> ActionResult:
    cleaned = clean_query(query)
    if into in ctx.workspace.names():
        raise ActionError(f"A dataset '{into}' already exists; choose a new name")
    frames = {name: ctx.workspace.get(name).lazy() for name in ctx.workspace.names()}
    # Both flags off: the query reads the datasets above and nothing else.
    context = pl.SQLContext(frames=frames, eager=False, allow_file_reads=False, allow_file_writes=False)
    try:
        result = context.execute(cleaned)
        result.collect_schema()
    except pl.exceptions.PolarsError as exc:
        if not ctx.settings.send_cell_values and ctx.origin == "model":
            raise
        raise ActionError(f"The query failed: {exc}") from None
    dataset = ctx.workspace.add(into, result)
    return ActionResult(f"Query result is dataset {dataset.name}", dataset=dataset.name)


def register(api) -> None:
    api.add_action(Action(
        "sql", "SQL query", "Run one SELECT over the datasets (each dataset is a table) into a new dataset. "
        "Use this only for what the other actions cannot express.",
        (Param("query", "str", "A SELECT statement"), Param("into", "str", "Name of the new dataset")),
        sql, menu="Data"))
