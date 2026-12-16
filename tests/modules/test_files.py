import gzip

import polars as pl
import pytest

from frameharness.core import ActionError

DATA = pl.DataFrame({"id": [1, 2], "name": ["a", "b,c"], "ratio": [0.5, None]})


@pytest.mark.parametrize("suffix", ["csv", "csv.gz", "tsv", "parquet", "json", "ndjson", "xlsx"])
def test_round_trip(app, tmp_path, suffix):
    app.workspace.add("t", DATA.lazy())
    path = tmp_path / f"out.{suffix}"
    app.run("export_file", {"dataset": "t", "path": str(path)})
    app.run("open_file", {"path": str(path), "name": "back"})
    assert app.workspace.get("back").frame().equals(DATA)


def test_gz_csv_is_read(app, tmp_path):
    path = tmp_path / "x.csv.gz"
    path.write_bytes(gzip.compress(b"a\n1\n"))
    app.run("open_file", {"path": str(path)})
    assert app.workspace.get("x").row_count() == 1


def test_overwrite_needs_the_flag_and_may_replace_its_own_source(app, csv_file):
    app.run("open_file", {"path": str(csv_file)})
    with pytest.raises(ActionError, match="exists"):
        app.run("export_file", {"dataset": "frames", "path": str(csv_file)})
    app.run("filter_rows", {"dataset": "frames", "conditions": [{"column": "id", "op": "le", "value": "2"}]})
    app.run("export_file", {"dataset": "frames", "path": str(csv_file), "overwrite": True})
    assert pl.read_csv(csv_file).height == 2
    assert not list(csv_file.parent.glob(".*"))


def test_binary_and_nested_go_to_text_formats(app, tmp_path):
    app.workspace.add("t", pl.DataFrame({"b": [b"\x00\xff"], "l": [[1, 2]]}).lazy())
    app.run("export_file", {"dataset": "t", "path": str(tmp_path / "o.csv")})
    assert pl.read_csv(tmp_path / "o.csv").to_dicts() == [{"b": "00ff", "l": "[1, 2]"}]


def test_unreadable_or_unknown_files_add_nothing(app, tmp_path):
    (tmp_path / "x.zzz").write_text("?")
    (tmp_path / "bad.parquet").write_text("not parquet")
    for name in ("x.zzz", "bad.parquet", "missing.csv"):
        with pytest.raises(Exception):  # noqa: B017
            app.run("open_file", {"path": str(tmp_path / name)})
    assert app.workspace.names() == []
