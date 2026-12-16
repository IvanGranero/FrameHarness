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
        call("filter_rows", {"dataset": "frames", "conditions": [{"column": "name", "op": "eq", "value": "alpha"}]}, "2"),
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
        call("filter_rows", {"dataset": "frames", "conditions": [{"column": "who", "op": "regex", "value": "("}]}, "3"),
        "Done."])
    sent = str(model.requests)
    assert "zanzibar" not in sent and "quokka" not in sent
    assert "who" in sent and "hidden" in sent
