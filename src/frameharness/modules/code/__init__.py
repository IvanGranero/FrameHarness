"""``run_python``: Python with Polars over copies of datasets, run by PyHarness's command runner in its bubblewrap
sandbox. This module only hands the datasets over and reads the result back. Without a sandbox it does not run, unless
the caller grants ``"unsandboxed_code"`` (``App.run(..., allow=...)``): only a caller that asks the user before every
script may, since the code then has the user's permissions."""

import asyncio
import tempfile
from contextlib import suppress
from pathlib import Path

import polars as pl
from pyharness.sandbox import Sandbox
from pyharness.tools.workspace import Command, command_tool

from frameharness.core import Action, ActionError, ActionResult, Param, sandbox_hint

MAX_LINES, MAX_OUTPUT_CHARS, MAX_SECONDS = 100, 8000, 300
# Polars reserves address space per thread; the sandbox limits it.
ENVIRONMENT = {"POLARS_MAX_THREADS": "2", "_RJEM_MALLOC_CONF": "narenas:2,retain:false", "MALLOC_ARENA_MAX": "2"}


async def _execute(ctx, tool, code: str, seconds: int) -> dict:
    """Run the tool, stopping it (and everything it started) when the user presses Stop."""
    task = asyncio.ensure_future(tool.handler(code=code, timeout_s=seconds))
    try:
        while not (await asyncio.wait({task}, timeout=0.05))[0]:
            ctx.check_cancelled()
        return task.result()
    finally:
        if not task.done():
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task


def _python_tool(work: Path, unsandboxed: bool = False):
    """PyHarness's command runner (sandbox, time and output limits), running the code it is given. A sandbox that exists
    is always used; ``unsandboxed`` only matters when there is none."""
    sandbox = Sandbox.detect(write_roots=[work])
    if not sandbox.available:
        if not unsandboxed:
            hint = sandbox_hint(sandbox.reason)
            raise ActionError(f"Code only runs in a sandbox, and there is none here: {sandbox.reason}"
                              + (f" {hint}" if hint else ""))
        sandbox = Sandbox.none(sandbox.reason)

    def build(code: str) -> Command:
        return Command([sandbox.python_path, "-I", "-"], target=f"python: {code}", stdin=code.encode())

    parameters = {"type": "object", "properties": {"code": {"type": "string"}}, "required": ["code"]}
    return command_tool("python", "Run Python code.", parameters, build, work, sandbox=sandbox, env=ENVIRONMENT,
                        max_output_bytes=MAX_OUTPUT_CHARS, max_timeout_s=MAX_SECONDS)


def run_python(ctx, code, datasets=None, into=None, timeout_s=60) -> ActionResult:
    with tempfile.TemporaryDirectory(prefix="frameharness-code-") as folder:
        work = Path(folder)
        tool = _python_tool(work, "unsandboxed_code" in ctx.allow)
        for name in datasets or []:
            ctx.workspace.get(name).lazy().collect().write_parquet(work / f"{name}.parquet")
        outcome = asyncio.run(_execute(ctx, tool, code, timeout_s))
        if "error" in outcome:
            raise ActionError(outcome["error"])
        if outcome["exit_code"]:
            raise ActionError(f"The code failed (exit {outcome['exit_code']}):\n{outcome['output'][-900:]}")
        lines = outcome["output"].splitlines()
        cut = outcome["truncated"] or len(lines) > MAX_LINES
        message = "Ran the code" + ("" if outcome.get("sandboxed") else " WITHOUT a sandbox") + (
            " (output cut)" if cut else "")
        result, name = work / "result.parquet", None
        # A link could point at any file of the user's: only a plain file made in the sandbox is read back.
        if result.is_file() and not result.is_symlink():
            frame = pl.read_parquet(result, glob=False)
            name = ctx.workspace.add(into or "python_result", frame.lazy()).name
            message += f"; its result is the dataset {name}"
    return ActionResult(message, dataset=name, values=[{"output": line} for line in lines[:MAX_LINES]])


def register(api) -> None:
    api.add_action(Action(
        "run_python", "Run Python",
        "Run Python with polars, for anything the other "
        "actions cannot do. It runs in a sandbox (no network, no access to the user's files) when the system has one; "
        "otherwise the user reads and approves each script and it runs with their permissions. Each dataset listed is "
        "readable as '<name>.parquet' in the working directory. Print what you want to see; write 'result.parquet' "
        "to make a new dataset.",
        (Param("code", "str", "The Python program"),
         Param("datasets", "strings", "Datasets the code reads", required=False),
         Param("into", "str", "Name for the dataset made from result.parquet", required=False),
         Param("timeout_s", "int", "Seconds before it is stopped", required=False, default=60)),
        run_python, effects=frozenset({"exec"}), needs_cell_values=True))
    api.add_prompt("When no other action or group can do what is asked, for example counting or measuring something "
                   "inside each value, do it with run_python instead of saying it cannot be done.")
