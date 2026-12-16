import polars as pl
import pytest

from frameharness.core import ActionError


@pytest.fixture
def frames(app):
    app.workspace.add("t", pl.LazyFrame({"id": [1, 1, 2, 3], "data": [b"Radio", b"\x00FM", b"\x00\x01", None]}))
    return app


def test_top_n_by_printable_characters_in_one_query(frames):
    result = frames.run("query", {
        "dataset": "t", "columns": [{"name": "n", "expression": "printable_count(pl.col('data'))"}],
        "group_by": ["id"], "aggregations": [{"name": "printable", "expression": "pl.col('n').sum()"},
                                             {"name": "rows", "expression": "pl.len()"}],
        "sort_by": "printable", "descending": True, "limit": 2, "answer_only": True})
    assert result.values == [{"id": 1, "printable": 7, "rows": 2}, {"id": 2, "printable": 0, "rows": 1}]
    assert frames.workspace.get("t").steps == () and "nothing was changed" in result.message


def test_it_is_a_step_that_can_be_undone(frames):
    frames.run("query", {"dataset": "t", "filter": "pl.col('data').is_not_null() & ~(pl.col('id') > 1)",
                         "columns": [{"name": "size", "expression": "pl.col('data').bin.size() * 2"},
                                     {"name": "kind", "expression":
                                      "pl.when(pl.col('size') > 8).then(pl.lit('long')).otherwise(pl.lit('short'))"}]})
    assert frames.workspace.get("t").frame().select("size", "kind").rows() == [(10, "long"), (6, "short")]
    frames.run("undo", {"dataset": "t"})
    assert frames.workspace.get("t").row_count() == 4


@pytest.mark.parametrize("text", [
    "__import__('os')", "open('/etc/passwd')", "pl.read_csv('/etc/passwd')", "pl.scan_parquet('x')",
    "(lambda: 1)()", "pl.col('id').map_elements(print)", "pl.col('id').pipe(print)", "pl.col('id').__class__",
    "().__class__.__bases__", "pl.col('id').meta.serialize()", "pl.Expr.deserialize(b'x')", "pl.col('id').inspect()",
    "getattr(pl, 'read_csv')", "pl.api.register_expr_namespace('a')", "[x for x in (1,)]", "f'{pl}'",
    "pl.lit('a' * 1000000000)", "pl.lit(10 ** 10 ** 10)", "pl.col('id').filter(**{})", "pl", "1", "pl.col('id')[0]",
])
def test_nothing_outside_the_list_can_be_reached(frames, text):
    with pytest.raises(ActionError):
        frames.run("query", {"dataset": "t", "filter": text})
    assert frames.workspace.get("t").steps == ()


def test_the_model_gets_query_in_place_of_the_narrow_tools(app):
    offered = {name for name, action in app.registry.actions.items() if action.for_model}
    assert "query" in offered
    assert not offered & {"filter_rows", "sort_rows", "derive_column", "group_aggregate", "rank_column", "window",
                          "fill_nulls", "drop_nulls", "cast_column", "add_ascii_column"}
