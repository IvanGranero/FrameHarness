import pytest

from frameharness.core import ActionError, App, CoreSettings
from frameharness.core.preview import render
from frameharness.core.schema import tool_schema


def test_open_and_filter(app, csv_file):
    app.run("open_file", {"path": str(csv_file)})
    app.run("filter_rows", {"dataset": "frames", "conditions": [{"column": "name", "op": "eq", "value": "alpha"}]})
    assert app.workspace.get("frames").frame()["id"].to_list() == [1, 3]
    assert [name for name, _ in app.log] == ["open_file", "filter_rows"]


def test_undo_redo_and_into(app, csv_file):
    app.run("open_file", {"path": str(csv_file)})
    condition = [{"column": "length", "op": "gt", "value": "2"}]
    app.run("filter_rows", {"dataset": "frames", "conditions": condition, "into": "long"})
    assert app.workspace.get("frames").row_count() == 4
    assert app.workspace.get("long").row_count() == 3
    app.run("undo", {"dataset": "long"})
    assert app.workspace.get("long").row_count() == 4
    app.run("redo", {"dataset": "long"})
    assert app.workspace.get("long").row_count() == 3
    with pytest.raises(ActionError, match="already exists"):
        app.run("filter_rows", {"dataset": "frames", "conditions": condition, "into": "long"})


@pytest.mark.parametrize("arguments, message", [
    ({"dataset": "nope", "conditions": []}, "non-empty"),
    ({"dataset": "frames"}, "Missing argument"),
    ({"dataset": "frames", "conditions": [{"column": "zz", "op": "eq", "value": "1"}]}, "Unknown column"),
    ({"dataset": "frames", "conditions": [{"column": "id", "op": "like", "value": "1"}]}, "one of"),
    ({"dataset": "frames", "conditions": [{"column": "id", "op": "eq", "value": "x"}]}, "not a value"),
    ({"dataset": "frames", "conditions": [{"column": "id", "op": "eq", "value": "1"}], "extra": 1}, "Unknown argument"),
])
def test_bad_arguments_add_no_step(app, csv_file, arguments, message):
    app.run("open_file", {"path": str(csv_file)})
    with pytest.raises(ActionError, match=message):
        app.run("filter_rows", arguments)
    assert app.workspace.get("frames").steps == ()


def test_quick_filter_replaces_itself(app, csv_file):
    app.run("open_file", {"path": str(csv_file)})
    app.run("filter_value", {"dataset": "frames", "column": "name", "values": ["alpha"]})
    app.run("filter_value", {"dataset": "frames", "column": "name", "values": ["bravo"]})
    dataset = app.workspace.get("frames")
    assert len(dataset.steps) == 1 and dataset.frame()["id"].to_list() == [2]


def test_app_without_modules():
    app = App(entry_points=[])
    assert app.failures == [] and "list_datasets" in app.registry.actions and "open_file" not in app.registry.actions


class _Broken:
    name = "broken"

    def load(self):
        raise ImportError("No module named 'scapy'")


class _Half:
    name = "half"

    def load(self):
        def register(api):
            api.add_prompt("half")
            raise RuntimeError("boom")

        return register


def test_failed_modules_are_reported_and_add_nothing():
    app = App(entry_points=[_Broken(), _Half()])
    assert [f.name for f in app.failures] == ["broken", "half"]
    assert "scapy" in app.failures[0].error and app.registry.prompts == []


def test_disabled_module_is_not_loaded():
    app = App(settings=CoreSettings(disabled_modules=("analysis",)))
    assert "filter_rows" not in app.registry.actions and "analysis" in app.module_names


def _objects(schema):
    if isinstance(schema, dict):
        if schema.get("type") == "object" or "properties" in schema:
            yield schema
        for value in schema.values():
            yield from _objects(value)
    elif isinstance(schema, list):
        for value in schema:
            yield from _objects(value)


def test_nested_objects_are_strict(app):
    for action in app.registry.actions.values():
        schema = tool_schema(action)
        assert schema["additionalProperties"] is False
        for nested in [o for o in _objects(schema) if o is not schema and "additionalProperties" in o]:
            assert nested["additionalProperties"] is False
            assert sorted(nested["required"]) == sorted(nested["properties"])


def test_preview_is_capped_and_can_hide_values(tmp_path):
    path = tmp_path / "big.csv"
    path.write_text("secret\n" + "\n".join("s3cr3t" + "x" * 500 for _ in range(100)))
    app = App()
    result = app.run("open_file", {"path": str(path)})
    shown = render(result, app.workspace, app.settings)
    assert shown["truncated"] and shown["rows"] == 100 and len(shown["sample"]) <= 20
    hidden = render(result, app.workspace, CoreSettings(send_cell_values=False))
    assert "sample" not in hidden and "s3cr3t" not in str(hidden)
