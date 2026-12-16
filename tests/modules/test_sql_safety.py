"""The model can reach no file and change nothing through SQL or an expression."""

import polars as pl
import pytest

from frameharness.core import ActionError


@pytest.fixture
def table(app, tmp_path):
    app.workspace.add("t", pl.DataFrame({"a": [1, 2]}).lazy())
    secret = tmp_path / "secret.csv"
    secret.write_text("key\nTOPSECRET\n")
    return app, secret


QUERIES = (
    "SELECT * FROM read_csv('{f}')", "SELECT * FROM read_parquet('{f}')", "SELECT * FROM read_json('{f}')",
    "SELECT * FROM '{f}'", "SELECT * FROM \"{f}\"", "SELECT * FROM t UNION ALL SELECT * FROM read_csv('{f}')",
    "WITH x AS (SELECT * FROM read_csv('{f}')) SELECT * FROM x", "SELECT * FROM read_ipc('{f}')",
    "COPY (SELECT * FROM t) TO '{f}'", "COPY t FROM '{f}'", "INSERT INTO t VALUES (3)", "DROP TABLE t",
    "DELETE FROM t", "TRUNCATE TABLE t", "CREATE TABLE z AS SELECT * FROM t", "SELECT 1; DROP TABLE t",
    "/* SELECT */ DROP TABLE t", "-- SELECT\nDROP TABLE t", "SELECT '--' AS c; DROP TABLE t", "SELECT a FROM t /*",
)


@pytest.mark.parametrize("query", QUERIES)
def test_sql_cannot_reach_files_or_change_data(table, query):
    app, secret = table
    before = secret.read_bytes()
    with pytest.raises(ActionError):
        app.run("sql", {"query": query.format(f=secret), "into": "out"})
    assert secret.read_bytes() == before
    assert app.workspace.names() == ["t"] and app.workspace.get("t").row_count() == 2


def test_sql_select_works(table):
    app, _ = table
    app.run("sql", {"query": "-- a comment; with a semicolon\nSELECT a * 2 AS b FROM t;", "into": "out"})
    assert app.workspace.get("out").frame()["b"].to_list() == [2, 4]


@pytest.mark.parametrize("expression", [
    "read_csv('{f}')", "(SELECT key FROM read_csv('{f}'))", "read_parquet('{f}')", "read_text('{f}')",
    "a; DROP TABLE t", "(SELECT key FROM '{f}')",
])
def test_expression_cannot_reach_files(table, expression):
    app, secret = table
    with pytest.raises(Exception):  # noqa: B017 - refused when parsed or when first run
        app.run("derive_column", {"dataset": "t", "name": "x", "expression": expression.format(f=secret)})
    dataset = app.workspace.get("t")
    assert dataset.steps == () or "TOPSECRET" not in str(dataset.frame())
