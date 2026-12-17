import asyncio

from pyharness.testing import ScriptedCall, ScriptedModel, ScriptedReply

from frameharness.core import App, CoreSettings
from frameharness.core.agent import ChatAgent


def call(name, arguments, number="1"):
    return ScriptedReply(calls=[ScriptedCall(number, name, arguments)])


def converse(app, steps, *, allow=True):
    model = ScriptedModel(steps)
    asked = []

    def approve(name, arguments):
        asked.append(name)
        return allow

    async def go():
        return await ChatAgent(app, model, approve=approve).send("do it", active_dataset="frames")

    return asyncio.run(go()), model, asked


def test_chat_opens_and_filters(app, csv_file):
    result, model, asked = converse(app, [
        call("open_file", {"path": str(csv_file)}),
        call("query", {"dataset": "frames", "filter": "pl.col('name') == 'alpha'"}, "2"),
        "Done."])
    assert result.text == "Done." and asked == ["open_file"]
    assert app.workspace.get("frames").frame()["id"].to_list() == [1, 3]


def test_denied_open_changes_nothing(app, csv_file):
    converse(app, [call("open_file", {"path": str(csv_file)}), "No."], allow=False)
    assert app.workspace.names() == []


def test_no_values_reach_the_model(tmp_path):
    path = tmp_path / "t.csv"
    path.write_text("who,n\nzanzibar,1\nquokka,x\n")
    app = App(settings=CoreSettings(send_cell_values=False))
    app.run("open_file", {"path": str(path), "name": "frames"})
    _, model, _ = converse(app, [
        call("describe_dataset", {"dataset": "frames"}, "1"),
        call("value_counts", {"dataset": "frames", "column": "who"}, "2"),
        call("query", {"dataset": "frames", "filter": "pl.col('who').str.contains('(')"}, "3"),
        "Done."])
    sent = str(model.requests)
    assert "zanzibar" not in sent and "quokka" not in sent
    assert "who" in sent and "hidden" in sent


def test_each_request_starts_with_the_datasets(app, csv_file):
    app.run("open_file", {"path": str(csv_file), "name": "frames"})
    _, model, _ = converse(app, ["Done."])
    sent = next(m["content"] for m in model.requests[0]["messages"] if "[loaded datasets]" in str(m.get("content"))
                and m["role"] == "user")
    assert '"frames" (active), 4 rows: "id" Int64, "name" String, "length" Int64' in sent and sent.endswith("do it")
    assert "alpha" not in sent and "list_datasets" not in model.requests[0]["tools"]


def test_chat_runs_code_without_a_sandbox_only_when_the_user_allows_it(app, csv_file):
    from dataclasses import replace

    import polars as pl

    from frameharness.core import ActionResult

    seen = []

    def handler(ctx, code, datasets=None, into=None, timeout_s=60):
        seen.append(ctx.allow)
        return ActionResult("Ran the code", values=[{"output": "ok"}])

    app.registry.actions["run_python"] = replace(app.registry.actions["run_python"], handler=handler)
    result, _, asked = converse(app, [call("run_python", {"code": "print(1)"}), "Done."])
    assert result.text == "Done." and asked == ["run_python"] and seen == [{"unsandboxed_code"}]
    seen.clear()
    converse(app, [call("run_python", {"code": "print(1)"}), "No."], allow=False)
    assert seen == []  # denied: nothing ran
