"""``run_python``: Python with Polars over copies of datasets, inside PyHarness's bubblewrap sandbox. Without a
sandbox it does not run at all."""

import subprocess
import sys
import tempfile
import time
from pathlib import Path

import polars as pl
from pyharness.sandbox import Sandbox

from frameharness.core import Action, ActionError, ActionResult, Param

MAX_LINES, MAX_OUTPUT_CHARS, MAX_SECONDS = 100, 8000, 300
# Polars reserves address space per thread; the sandbox limits it.
ENVIRONMENT = {"POLARS_MAX_THREADS": "2", "_RJEM_MALLOC_CONF": "narenas:2,retain:false", "MALLOC_ARENA_MAX": "2"}


def _text(handle) -> str:
    handle.seek(0)
    return handle.read(MAX_OUTPUT_CHARS * 4).decode(errors="replace")


def _execute(ctx, sandbox, work: Path, seconds: int) -> str:
    options = sandbox.process_options()
    options["env"].update(ENVIRONMENT)
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as errors:  # outside what the code can reach
        process = subprocess.Popen(sandbox.command([sys.executable, "-I", "main.py"], work), stdin=subprocess.DEVNULL,
                                   stdout=out, stderr=errors, **options)
        end = time.monotonic() + seconds
        try:
            while process.poll() is None:
                ctx.check_cancelled()
                if time.monotonic() > end:
                    raise ActionError(f"The code was stopped after {seconds} seconds")
                time.sleep(0.05)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
        if process.returncode:
            raise ActionError(f"The code failed (exit {process.returncode}):\n{_text(errors)[-900:]}")
        return _text(out)


def run_python(ctx, code, datasets=None, into=None, timeout_s=60) -> ActionResult:
    with tempfile.TemporaryDirectory(prefix="frameharness-code-") as folder:
        work = Path(folder)
        sandbox = Sandbox.detect(read_roots=[sys.prefix], write_roots=[work])
        if not sandbox.available:
            raise ActionError(f"Code only runs in a sandbox, and there is none here: {sandbox.reason}")
        for name in datasets or []:
            ctx.workspace.get(name).lazy().collect().write_parquet(work / f"{name}.parquet")
        (work / "main.py").write_text(code, encoding="utf-8")
        output = _execute(ctx, sandbox, work, max(1, min(timeout_s, MAX_SECONDS)))
        lines = output[:MAX_OUTPUT_CHARS].splitlines()[:MAX_LINES]
        message = "Ran the code" + (" (output cut)" if len(output.splitlines()) > len(lines) else "")
        result, name = work / "result.parquet", None
        # A link could point at any file of the user's: only a plain file made in the sandbox is read back.
        if result.is_file() and not result.is_symlink():
            frame = pl.read_parquet(result, glob=False)
            name = ctx.workspace.add(into or "python_result", frame.lazy()).name
            message += f"; its result is the dataset {name}"
    return ActionResult(message, dataset=name, values=[{"output": line} for line in lines])


def register(api) -> None:
    api.add_action(Action(
        "run_python", "Run Python",
        "Run Python with polars in a sandbox (no network, no access to the user's files). Each dataset listed is "
        "readable as '<name>.parquet' in the working directory. Print what you want to see; write 'result.parquet' "
        "to make a new dataset.",
        (Param("code", "str", "The Python program"),
         Param("datasets", "strings", "Datasets the code reads", required=False),
         Param("into", "str", "Name for the dataset made from result.parquet", required=False),
         Param("timeout_s", "int", "Seconds before it is stopped", required=False, default=60)),
        run_python, effects=frozenset({"exec"}), needs_cell_values=True))
    api.add_group("code", "write and run your own Python (sandboxed) when no other tool can do the job", ("run_python",))
