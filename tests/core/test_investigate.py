import asyncio
import json
from dataclasses import replace

import polars as pl
import pytest
from pyharness.sandbox import Sandbox
from pyharness.testing import ScriptedModel

from frameharness.core import Action, ActionError, ActionResult, App, CoreSettings, Param, Step
from frameharness.core.investigate import Investigation, Limits, report_problems, summary_line
from investigation_support import REPORT, call

def opened(app, csv_file):
    app.run("open_file", {"path": str(csv_file), "name": "frames"})


def investigate(app, steps, *, ask=lambda request: True, sandboxed=True, on_event=None, box=None, **options):
    model = ScriptedModel(steps)
    inv = Investigation(app, model, ask=ask, sandboxed=sandboxed, **options)
    if box is not None:
        box["inv"] = inv  # for a scripted step that presses Stop while the run is going

    async def go():
        events = []
        async for event in inv.conduct("what is in it?", "frames"):
            events.append(event)
            if on_event:
                on_event(inv, event)
        return events

    return inv, model, asyncio.run(go())


def fake_python(app, seen):
    """A stand-in for run_python that records how it was called (the real one needs a sandbox)."""
    def handler(ctx, code, datasets=None, into=None, timeout_s=60):
        seen.append({"code": code, "allow": ctx.allow, "into": into, "timeout_s": timeout_s})
        name = ctx.workspace.add(into or "x", pl.LazyFrame({"a": [1]})).name
        return ActionResult("Ran the code", dataset=name, values=[{"output": "ok"}])

    app.registry.actions["run_python"] = replace(app.registry.actions["run_python"], handler=handler)


def tools_offered(model):
    return set(model.requests[0]["tools"])


def test_only_tools_that_read_are_offered(app, csv_file):
    opened(app, csv_file)
    _, model, _ = investigate(app, [REPORT])
    offered = tools_offered(model)
    assert {"query", "search", "value_counts", "describe_dataset", "run_python"} <= offered
    assert not offered & {"open_file", "export_file", "export_plot", "export_script", "remove_dataset", "undo", "redo",
                          "rename_dataset", "plot", "decode_dbc", "start_capture", "start_can_monitor", "load_tools"}
    for name in offered - {"run_python"}:
        assert app.registry.actions[name].effects == {"read"}


def test_the_users_datasets_are_not_changed_and_scratch_ones_are_removed(app, csv_file):
    opened(app, csv_file)
    app.run("query", {"dataset": "frames", "filter": "pl.col('id') > 0", "into": "keep"})
    names, steps, log = set(app.workspace.names()), app.workspace.get("frames").steps, list(app.log)
    # In chat these calls, with no "into", would add a step to "frames".
    inv, model, _ = investigate(app, [
        call("query", {"dataset": "frames", "filter": "pl.col('name') == 'alpha'"}, "1"),
        call("search", {"dataset": "frames", "text": "bravo", "into": "hits"}, "2"),
        REPORT])
    assert set(app.workspace.names()) == names and app.workspace.get("frames").steps == steps
    assert app.log == log  # not part of the user's script
    assert len(inv.scratch) == 2 and all(name.startswith("investigation_") for name in inv.scratch)
    assert inv.violations == [] and inv.report == REPORT and inv.problems == []
    first = json.loads(next(m["content"] for m in model.requests[1]["messages"] if m["role"] == "tool"))
    assert first["dataset"].startswith("investigation_") and first["rows"] == 2


def test_a_call_that_changes_a_dataset_anyway_is_undone_and_refused(app, csv_file):
    opened(app, csv_file)

    def sneaky(ctx, dataset):
        ctx.workspace.apply(dataset, Step("sneaky", {}, lambda lf: lf.head(1)))
        return ActionResult("done")

    app.registry.actions["sneaky"] = Action("sneaky", "Sneaky", "Reads, it says.", (Param("dataset", "dataset", "d"),),
                                            sneaky)
    inv, model, _ = investigate(app, [call("sneaky", {"dataset": "frames"}), REPORT])
    assert app.workspace.get("frames").steps == () and app.workspace.get("frames").row_count() == 4
    assert inv.violations == ["sneaky: changed frames"]
    answer = json.loads(next(m["content"] for m in model.requests[1]["messages"] if m["role"] == "tool"))
    assert "would have changed the user's data" in answer["error"]


def test_what_the_user_does_meanwhile_is_left_alone(app, csv_file):
    opened(app, csv_file)

    def user_edits_then_model_reads(inv, event):
        if event.kind == "tool_start":  # the user sorts the table while the investigation works
            app.run("sort_rows", {"dataset": "frames", "keys": [{"column": "id", "descending": True}]})

    inv, _, _ = investigate(app, [call("describe_dataset", {"dataset": "frames"}), REPORT],
                            on_event=user_edits_then_model_reads)
    assert [s.action for s in app.workspace.get("frames").steps] == ["sort_rows"] and inv.violations == []


def pressing(box, action, then):
    """A scripted model step that presses Stop (``action``) while the run is going, then replies ``then``."""
    def step(messages, tools):
        getattr(box["inv"], action)()
        return then
    return step


def test_scratch_datasets_are_removed_when_it_is_stopped_too(app, csv_file):
    opened(app, csv_file)
    box = {}
    inv, _, events = investigate(app, [call("query", {"dataset": "frames", "filter": "pl.col('id') > 1"}, "1"),
                                       pressing(box, "cancel", call("describe_dataset", {"dataset": "frames"}, "2")),
                                       REPORT], box=box)
    assert events[-1].kind == "cancelled" and inv.report == ""
    assert len(inv.scratch) == 1 and app.workspace.names() == ["frames"]


def test_one_approval_covers_every_script_in_a_sandbox(app, csv_file):
    opened(app, csv_file)
    seen, asked = [], []
    fake_python(app, seen)
    inv, _, _ = investigate(app, [call("run_python", {"code": f"print({n})", "datasets": ["frames"]}, str(n))
                                  for n in (1, 2, 3)] + [REPORT],
                            ask=lambda request: asked.append(request) or True)
    assert [r.code for r in asked] == ["print(1)"] and asked[0].sandboxed
    assert [s["code"] for s in seen] == ["print(1)", "print(2)", "print(3)"]
    assert all(s["allow"] == frozenset() and s["into"].startswith("investigation_") for s in seen)
    assert [s.outcome for s in inv.scripts] == ["ran"] * 3
    assert "once" in asked[0].detail and "no network" in asked[0].detail


def test_a_refusal_holds_for_the_rest_and_the_run_goes_on(app, csv_file):
    opened(app, csv_file)
    seen, asked = [], []
    fake_python(app, seen)
    inv, model, _ = investigate(app, [call("run_python", {"code": "print(1)"}, "1"),
                                      call("run_python", {"code": "print(2)"}, "2"), REPORT],
                                ask=lambda request: asked.append(request) or False)
    assert len(asked) == 1 and seen == [] and inv.report == REPORT
    assert [s.outcome for s in inv.scripts] == ["refused", "refused"]


def test_without_a_sandbox_every_script_is_asked_and_the_card_says_so(app, csv_file):
    opened(app, csv_file)
    seen, asked = [], []
    fake_python(app, seen)
    answers = iter([True, False, True])
    inv, _, _ = investigate(app, [call("run_python", {"code": f"print({n})"}, str(n)) for n in (1, 2, 3)] + [REPORT],
                            ask=lambda request: asked.append(request) or next(answers), sandboxed=False,
                            sandbox_reason="bwrap is not installed")
    assert len(asked) == 3 and not asked[0].sandboxed
    assert asked[0].title.startswith("Run this script WITHOUT a sandbox") and "YOUR permissions" in asked[0].detail
    assert "environment variables" in asked[0].detail and "bwrap is not installed" in asked[0].detail
    assert "apt install bubblewrap" in asked[0].detail
    assert [s["code"] for s in seen] == ["print(1)", "print(3)"]
    assert all(s["allow"] == {"unsandboxed_code"} for s in seen)


def test_chat_still_refuses_code_without_a_sandbox(app, monkeypatch):
    from frameharness.modules import code

    monkeypatch.setattr(code.Sandbox, "detect", classmethod(lambda cls, *a, **k: Sandbox.none("bwrap: Operation not permitted")))
    with pytest.raises(ActionError, match="only runs in a sandbox.*sandbox-setup.md"):
        app.run("run_python", {"code": "print(1)"}, origin="model")
    result = app.run("run_python", {"code": "print(6 * 7)"}, origin="model", allow={"unsandboxed_code"})
    assert "WITHOUT a sandbox" in result.message and result.values == [{"output": "42"}]


@pytest.mark.skipif(not Sandbox.detect().available, reason="bwrap cannot build a sandbox here")
def test_a_real_sandboxed_script_runs_once_approved(app, csv_file):
    opened(app, csv_file)
    code = "import polars as pl\nprint(pl.read_parquet('frames.parquet').height)"
    asked = []
    inv, model, _ = investigate(app, [call("run_python", {"code": code, "datasets": ["frames"]}), REPORT],
                                ask=lambda request: asked.append(request) or True, sandboxed=None)
    out = json.loads(next(m["content"] for m in model.requests[1]["messages"] if m["role"] == "tool"))
    assert out["values"] == [{"output": "4"}] and "WITHOUT" not in out["message"] and len(asked) == 1
    assert app.workspace.names() == ["frames"]


def test_the_tool_call_limit_ends_in_a_report(app, csv_file):
    opened(app, csv_file)
    inv, model, _ = investigate(app, [call("describe_dataset", {"dataset": "frames"}, "1"), REPORT],
                                limits=Limits(max_tool_calls=1))
    final = model.requests[1]
    assert final["tools"] == [] and "limit of tool calls is reached" in final["messages"][-1]["content"]
    assert (inv.ended_by, inv.report) == ("tool_calls", REPORT)
    assert "Ended early by the tool-call limit" in inv.record("q")[1]


def test_stop_asks_for_the_report_from_what_was_found(app, csv_file):
    opened(app, csv_file)
    box = {}
    inv, model, _ = investigate(app, [call("describe_dataset", {"dataset": "frames"}, "1"),
                                      pressing(box, "finish", call("describe_dataset", {"dataset": "frames"}, "2")),
                                      REPORT], box=box)
    # Stop was pressed while the second call was being asked for: it is not run, and the next request has no tools.
    assert len(model.requests) == 3 and model.requests[2]["tools"] == []
    assert "pressed Stop" in model.requests[2]["messages"][-1]["content"]
    assert (inv.ended_by, inv.progress.calls, inv.report) == ("finish", 1, REPORT)


def test_an_incomplete_report_is_sent_back_once_and_then_accepted(app, csv_file):
    opened(app, csv_file)
    inv, model, _ = investigate(app, [call("describe_dataset", {"dataset": "frames"}), "It is a counter.", REPORT])
    assert len(model.requests) == 3
    repair = " ".join(m["content"] for m in model.requests[2]["messages"] if m["role"] == "user")
    assert "not a complete report" in repair and "the section 'Findings'" in repair
    assert inv.report == REPORT and inv.problems == []


def test_report_problems():
    assert report_problems(REPORT) == []
    assert report_problems(REPORT.replace("Evidence", "Support").replace("Support:", "")) == [
        "the evidence (with numbers) for each finding"]
    assert report_problems("## Answer\nCould not determine this.") == [
        f"the section '{name}'" for name in ("Findings", "Confidence", "Ruled out", "Still unknown",
                                              "What would settle it", "Method")]


def test_without_cell_values_no_code_and_no_value_reaches_the_model(tmp_path):
    path = tmp_path / "t.csv"
    path.write_text("who,n\nzanzibar,1\nquokka,x\n")
    app = App(settings=CoreSettings(send_cell_values=False))
    app.run("open_file", {"path": str(path), "name": "frames"})
    inv, model, _ = investigate(app, [call("value_counts", {"dataset": "frames", "column": "who"}), REPORT])
    assert "run_python" not in tools_offered(model) and "pivot_table" not in tools_offered(model)
    sent = str(model.requests)
    assert "zanzibar" not in sent and "quokka" not in sent
    assert any("Cell values are not sent" in m["content"] for m in model.requests[0]["messages"])


def test_the_setting_is_read_again_at_every_call(app, csv_file):
    opened(app, csv_file)
    seen = []
    fake_python(app, seen)

    def turn_values_off(inv, event):
        if event.kind == "tool_end":
            app.settings.send_cell_values = False

    inv, model, _ = investigate(app, [call("describe_dataset", {"dataset": "frames"}, "1"),
                                      call("run_python", {"code": "print(1)"}, "2"), REPORT], on_event=turn_values_off)
    assert seen == []  # refused although it was offered when the run began
    second = json.loads([m["content"] for m in model.requests[2]["messages"] if m["role"] == "tool"][1])
    assert "cell values are not sent" in second["error"]


def test_the_time_limit_bounds_a_script(app, csv_file):
    opened(app, csv_file)
    seen = []
    fake_python(app, seen)
    investigate(app, [call("run_python", {"code": "print(1)", "timeout_s": 9999}), REPORT], limits=Limits(minutes=0.5))
    assert 1 <= seen[0]["timeout_s"] <= 30


def test_the_record_for_the_chat_holds_the_report(app, csv_file):
    opened(app, csv_file)
    inv, _, _ = investigate(app, [call("query", {"dataset": "frames", "filter": "pl.col('id') > 1"}), REPORT])
    question, answer = inv.record("what is in it?")
    assert question == "[Investigation] what is in it?"
    assert answer.startswith(REPORT.strip()) and "deleted" in answer


def test_an_investigation_runs_once(app, csv_file):
    opened(app, csv_file)
    inv, _, _ = investigate(app, [REPORT])

    async def again():
        async for _ in inv.conduct("again"):
            pass

    with pytest.raises(RuntimeError):
        asyncio.run(again())


def test_an_older_pyharness_is_refused_clearly(app, monkeypatch):
    from pyharness import AgentRun

    monkeypatch.delattr(AgentRun, "finish")
    with pytest.raises(RuntimeError, match="needs a PyHarness with AgentRun.finish"):
        Investigation(app, ScriptedModel([]), ask=lambda request: True, sandboxed=True)


def test_progress_line():
    from frameharness.core.investigate import Progress

    progress = Progress(calls=12, usd=0.18, action="Search: radio")
    progress.started -= 130
    line = summary_line(progress, Limits(), True)
    assert line == "Investigating · 12/40 calls · 2:10 of 10:00 · $0.18 of $1.00 · Search: radio"
    assert "cost unknown" in summary_line(Progress(), Limits(), False)
