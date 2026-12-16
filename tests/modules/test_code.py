import asyncio
import threading
import time

import polars as pl
import pytest
from pyharness.sandbox import Sandbox
from pyharness.testing import ScriptedCall, ScriptedModel, ScriptedReply

from frameharness.core import ActionError, Cancelled
from frameharness.core.agent import ChatAgent

pytestmark = pytest.mark.skipif(not Sandbox.detect().available, reason="no bubblewrap sandbox on this system")


def test_code_reads_datasets_and_returns_one(app):
    app.workspace.add("t", pl.LazyFrame({"n": [1, 2, 3]}))
    code = ("import polars as pl\nf = pl.read_parquet('t.parquet')\nprint(f['n'].sum())\n"
            "f.with_columns(double=pl.col('n') * 2).write_parquet('result.parquet')")
    result = app.run("run_python", {"code": code, "datasets": ["t"], "into": "d"})
    assert result.values == [{"output": "6"}]
    assert app.workspace.get("d").frame()["double"].to_list() == [2, 4, 6]


def test_the_sandbox_hides_files_environment_and_network(app, tmp_path, monkeypatch):
    secret = tmp_path.parent / "secret.txt"
    secret.write_text("s")
    monkeypatch.setenv("FRAMEHARNESS_API_KEY", "k")
    code = f"""
import os, socket
print(os.path.exists({__file__!r}), 'FRAMEHARNESS_API_KEY' in os.environ, os.path.exists({str(secret)!r}))
try: socket.create_connection(('192.0.2.1', 80), 1)
except OSError: print('no network')
"""
    assert [v["output"] for v in app.run("run_python", {"code": code}).values] == ["False False False", "no network"]


def test_a_linked_result_is_not_followed(app, tmp_path):
    outside = tmp_path / "private.parquet"
    pl.DataFrame({"secret": [1]}).write_parquet(outside)
    result = app.run("run_python", {"code": f"import os\nos.symlink({str(outside)!r}, 'result.parquet')"})
    assert result.dataset is None and app.workspace.names() == []


def test_errors_and_timeouts(app):
    with pytest.raises(ActionError, match="ZeroDivisionError"):
        app.run("run_python", {"code": "1/0"})
    with pytest.raises(ActionError, match="stopped after 1"):
        app.run("run_python", {"code": "while True: pass", "timeout_s": 1})


def test_stop_ends_running_code(app):
    cancel = threading.Event()
    threading.Timer(0.5, cancel.set).start()
    started = time.monotonic()
    with pytest.raises(Cancelled):
        app.run("run_python", {"code": "while True: pass"}, cancel=cancel)
    assert time.monotonic() - started < 10 and app.workspace.names() == []


def test_the_model_needs_approval_to_run_code(app):
    asked = []

    async def deny(name, arguments):
        asked.append(name)
        return False

    model = ScriptedModel([
        ScriptedReply(calls=[ScriptedCall("1", "load_tools", {"group": "code"})]), "Loading.",
        ScriptedReply(calls=[ScriptedCall("2", "run_python", {
            "code": "open('result.parquet','w')", "datasets": None, "into": None, "timeout_s": None})]), "No.",
    ])

    async def go():
        async for _ in ChatAgent(app, model, approve=deny).converse("run it"):
            pass

    asyncio.run(go())
    assert asked == ["run_python"] and app.workspace.names() == []


def test_the_approval_card_shows_all_of_the_code(qapp):
    from PyQt6.QtWidgets import QPlainTextEdit

    from frameharness.gui.approval_card import ApprovalCard, ApprovalRequest

    code = "x = 1\n" * 3000 + "print('the last line')"
    card = ApprovalCard(ApprovalRequest("1", "Allow?", code), lambda *_: None)
    assert card.findChild(QPlainTextEdit).toPlainText() == code
