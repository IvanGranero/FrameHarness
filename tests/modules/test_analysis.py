import base64

import polars as pl
import pytest

from frameharness.core import ActionError


@pytest.fixture
def frames(app):
    app.workspace.add("t", pl.DataFrame({
        "id": [1, 2, 3, 4], "name": ["alpha", "bravo", "alpha", None], "size": [3, 8, 9, 2],
        "payload": [b"\x27\x01hello", b"\x00\x01", base64.b64encode(b"password=1234"), None],
    }).lazy())
    app.workspace.add("u", pl.DataFrame({"key": ["alpha", "bravo"], "rank": [10, 20]}).lazy())
    return app


def run(app, action, **arguments):
    result = app.run(action, {"dataset": "t", **arguments})
    return app.workspace.get(result.dataset).frame()


@pytest.mark.parametrize("arguments, ids", [
    ({"text": "alph"}, [1, 3]),
    ({"text": "^br"}, [2]),
    ({"text": "hello", "columns": ["payload"]}, [1]),
    ({"text": "27 01"}, [1]),
    ({"text": r"\x00\x01", "columns": ["payload"]}, [2]),
])
def test_search(frames, arguments, ids):
    assert run(frames, "search", **arguments)["id"].to_list() == ids


@pytest.mark.parametrize("op, value, values, ids", [
    ("in", None, ["1", "4"], [1, 4]), ("is_null", None, None, []), ("ge", "3", None, [3, 4]),
])
def test_filter_operators(frames, op, value, values, ids):
    condition = {"column": "id", "op": op, "value": value, "values": values}
    assert run(frames, "filter_rows", conditions=[condition])["id"].to_list() == ids


def test_filter_binary_and_any(frames):
    conditions = [{"column": "payload", "op": "starts_with", "value": "2701"},
                  {"column": "name", "op": "eq", "value": "bravo"}]
    assert run(frames, "filter_rows", conditions=conditions, match="any")["id"].to_list() == [1, 2]


def test_column_actions(frames):
    assert run(frames, "select_columns", columns=["name", "id"]).columns == ["name", "id"]
    assert run(frames, "rename_columns", renames=[{"from": "name", "to": "who"}]).columns == ["who", "id"]
    assert run(frames, "undo") is not None
    out = run(frames, "cast_column", column="id", dtype="string")
    assert out["id"].dtype == pl.String


def test_cast_reports_lost_values(frames):
    result = frames.run("cast_column", {"dataset": "t", "column": "name", "dtype": "int64"})
    assert "3 value(s)" in result.message and "alpha" not in result.message


def test_derive_rank_window_sort(frames):
    assert run(frames, "derive_column", name="bits", column="size", operation="multiply", value="8")["bits"].to_list() == [24, 64, 72, 16]
    assert run(frames, "rank_column", column="size", name="r")["r"].to_list() == [2, 3, 4, 1]
    assert run(frames, "window", column="size", function="cum_sum", name="total")["total"].to_list() == [3, 11, 20, 22]
    out = run(frames, "window", column="size", function="rolling_sum", name="roll", size=2)
    assert out["roll"].to_list() == [None, 11, 17, 11]
    out = run(frames, "window", column="size", function="cum_sum", name="per", partition_by=["name"])
    assert out["per"].to_list() == [3, 8, 12, 2]
    out = run(frames, "sort_rows", keys=[{"column": "size", "descending": True}])
    assert out["size"].to_list() == [9, 8, 3, 2]


def test_group_dedup_nulls(frames):
    app = frames
    out = app.run("group_aggregate", {"dataset": "t", "by": ["name"], "into": "g", "aggregations": [
        {"function": "count"}, {"function": "sum", "column": "size"}]})
    assert app.workspace.get(out.dataset).frame()["size_sum"].to_list() == [12, 8, 2]
    assert run(app, "deduplicate", columns=["name"])["id"].to_list() == [1, 2, 4]
    assert run(app, "undo").height == 4
    assert run(app, "drop_nulls", columns=["name"])["id"].to_list() == [1, 2, 3]
    assert run(app, "undo").height == 4
    assert run(app, "fill_nulls", columns=["name"], strategy="value", value="?")["name"].to_list()[-1] == "?"


def test_join_concat_pivot_unpivot(frames):
    app = frames
    app.run("join_datasets", {"dataset": "t", "other": "u", "on": [{"left": "name", "right": "key"}], "into": "j"})
    assert app.workspace.get("j").frame()["rank"].to_list() == [10, 20, 10]
    app.run("concat_datasets", {"datasets": ["u", "u"], "into": "c"})
    assert app.workspace.get("c").row_count() == 4
    app.run("pivot_table", {"dataset": "j", "on": "name", "index": ["id"], "values": "size", "into": "p"})
    assert app.workspace.get("p").frame().columns == ["id", "alpha", "bravo"]
    app.run("unpivot", {"dataset": "p", "on": ["alpha", "bravo"], "index": ["id"], "into": "n"})
    assert app.workspace.get("n").row_count() == 6


def test_strings_and_base64(frames):
    assert run(frames, "extract_strings", column="payload")["payload_strings"].to_list()[0] == "hello"
    out = run(frames, "decode_base64", column="payload")
    assert out["payload_base64"].to_list()[2] == "password=1234"


def test_export_script_replays(app, csv_file, tmp_path):
    import subprocess
    import sys

    app.run("open_file", {"path": str(csv_file)})
    app.run("filter_rows", {"dataset": "frames", "conditions": [{"column": "length", "op": "gt", "value": "2"}]})
    app.run("derive_column", {"dataset": "frames", "name": "twice", "column": "length", "operation": "multiply", "value": "2"})
    app.run("undo", {"dataset": "frames"})
    app.run("group_aggregate", {"dataset": "frames", "by": ["name"], "into": "q",
                                "aggregations": [{"column": "id", "function": "count", "name": "n"}]})
    app.run("sort_rows", {"dataset": "q", "keys": [{"column": "name"}]})
    script, out = tmp_path / "replay.py", tmp_path / "out.csv"
    app.run("export_script", {"path": str(script)})
    with pytest.raises(ActionError, match="exists"):
        app.run("export_script", {"path": str(script)})
    script.write_text(script.read_text() + f"app.run('export_file', {{'dataset': 'q', 'path': {str(out)!r}}})\n")
    subprocess.run([sys.executable, str(script)], check=True, cwd=tmp_path)
    assert pl.read_csv(out).equals(app.workspace.get("q").frame().cast({"n": pl.Int64}))


def test_search_prefers_the_text_as_written_and_ignores_case(app):
    app.workspace.add("s", pl.LazyFrame({"v": ["a.b", "axb", "ALPHA", "[1]"]}))
    for text, expected, how in (("a.b", ["a.b"], "the text"), ("alpha", ["ALPHA"], "the text"),
                                ("[1]", ["[1]"], "the text"), ("^a.b$", ["a.b", "axb"], "pattern")):
        result = app.run("search", {"dataset": "s", "text": text, "replace_previous": True})
        assert app.workspace.get("s").frame()["v"].to_list() == expected and how in result.message
    assert len(app.workspace.get("s").steps) == 1
    assert app.run("search", {"dataset": "s", "text": "(", "replace_previous": True}).message == "No rows match"


def test_derive_operations(frames):
    assert run(frames, "derive_column", name="n", column="name", operation="uppercase")["n"][0] == "ALPHA"
    assert run(frames, "derive_column", name="s", column="size", operation="add", other_column="id")["s"][0] == 4
    assert run(frames, "derive_column", name="j", column="name", operation="join_text", value="!")["j"][0] == "alpha!"
    with pytest.raises(ActionError, match="either"):
        frames.run("derive_column", {"dataset": "t", "name": "x", "column": "size", "operation": "add"})
