import polars as pl
import pytest

from frameharness.core import ActionError

SPLIT = ["101562F197524144", "3000000000000000", "21494F20434F4E54", "22524F4C20554E49", "2354AAAAAAAAAAAA"]


def opened(app, tmp_path, frames, name="c", step=0.1):
    path = tmp_path / f"{name}.log"
    path.write_text("".join(f"({1 + i * step:.6f}) can0 {frame}\n" for i, frame in enumerate(frames)))
    app.run("open_file", {"path": str(path), "name": name})


def test_search_finds_text_split_over_frames(app, tmp_path):
    frames = ["7A8#" + SPLIT[0], "123#0511223344556677", "7A0#" + SPLIT[1], *("7A8#" + d for d in SPLIT[2:])]
    opened(app, tmp_path, frames)
    result = app.run("search", {"dataset": "c", "text": "radio control", "into": "hit"})
    assert "4 of them" in result.message
    assert app.workspace.get("hit").frame()["identifier"].to_list() == ["0x7a8"] * 4
    assert app.run("search", {"dataset": "c", "text": "rad.o +con", "count_only": True}).message.startswith("4 row")
    assert app.run("search", {"dataset": "c", "text": "nothing", "count_only": True}).message.startswith("No rows")
    assert app.workspace.names() == ["c", "hit"] and app.workspace.get("c").steps == ()
    app.run("reassemble_isotp", {"dataset": "c", "into": "m"})  # searched as it is, not joined again
    assert app.run("search", {"dataset": "m", "text": "radio", "count_only": True}).message == (
        "1 row(s) match the text; nothing was changed")
    app.run("cast_column", {"dataset": "c", "column": "can_id", "dtype": "string", "into": "s"})
    assert app.run("search", {"dataset": "s", "text": "radio", "count_only": True}).message.startswith("No rows")


def test_condition_groups_and_counting(app):
    import polars as pl

    app.workspace.add("t", pl.LazyFrame({"a": [1, 1, 2, 2], "b": [1, 2, 3, 4]}))
    conditions = [{"column": "a", "op": "eq", "value": "1"},
                  {"column": "b", "op": "eq", "value": "2", "group": "g"},
                  {"column": "b", "op": "eq", "value": "3", "group": "g"}]
    counted = app.run("filter_rows", {"dataset": "t", "conditions": conditions, "count_only": True})
    assert counted.message.startswith("1 row") and app.workspace.get("t").steps == ()
    app.run("filter_rows", {"dataset": "t", "conditions": conditions, "match": "any", "into": "o"})
    assert app.workspace.get("o").frame()["b"].to_list() == [1, 2]  # a = 1, or (b = 2 and b = 3)
    with pytest.raises(ActionError):
        app.run("filter_rows", {"dataset": "t", "conditions": [{"column": "z", "op": "eq", "value": "1"}]})


def test_summary_and_comparison(app, tmp_path):
    opened(app, tmp_path, ["100#0001", "200#AA00", "100#0001", "200#AA01"], "quiet")
    opened(app, tmp_path, ["100#0001", "200#AA00", "100#0901", "200#AA01", "300#FF"], "knob")
    app.run("summarize_can_ids", {"dataset": "quiet"})
    rows = app.workspace.get("quiet_ids").frame().to_dicts()
    assert [(r["identifier"], r["frames"], r["distinct_payloads"], r["changing_bytes"]) for r in rows] == [
        ("0x100", 2, 1, ""), ("0x200", 2, 2, "1")]
    assert rows[0]["period_ms"] == pytest.approx(200)
    app.run("compare_can_recordings", {"dataset": "quiet", "other": "knob", "into": "diff"})
    changed = app.workspace.get("diff").frame().to_dicts()
    assert [r["identifier"] for r in changed] == ["0x300", "0x100", "0x200"]
    assert (changed[1]["newly_changing_bytes"], changed[1]["new_payloads"]) == ("0", 1)
    assert changed[2]["newly_changing_bytes"] == ""


def test_hex_text_in_a_can_table_is_read_as_bytes(app, tmp_path):
    frames = {"identifier": ["0x7a8"] * 2, "protocol": ["CANFD"] * 2, "data": ["0548656c6c6f", "00"]}
    pl.DataFrame(frames).write_parquet(tmp_path / "c.parquet")
    assert "read as bytes" in app.run("open_file", {"path": str(tmp_path / "c.parquet"), "name": "c"}).message
    assert app.run("search", {"dataset": "c", "text": "hello", "count_only": True}).message.startswith("1 row")
    app.run("reassemble_isotp", {"dataset": "c", "into": "m"})
    for name, frame in (("words", {"data": ["hello"]}), ("other", {"data": ["ab"]})):  # not hex, or not CAN
        pl.DataFrame(frame).write_parquet(tmp_path / f"{name}.parquet")
        app.run("open_file", {"path": str(tmp_path / f"{name}.parquet")})
        assert app.workspace.get(name).schema()["data"] == pl.String
    app.workspace.add("t", pl.LazyFrame({"can_id": [1], "data": ["0011"]}))
    with pytest.raises(ActionError, match="binary_from_hex"):
        app.run("reassemble_isotp", {"dataset": "t"})
