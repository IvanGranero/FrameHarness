import polars as pl
import pytest

from frameharness.core import ActionError, App
from frameharness.modules.plot.spec import KINDS, compute

FRAME = pl.DataFrame({"t": [0.0, 1.0, 2.0, 3.0, 4.0, 5.0], "v": [1, 5, 2, 9, 3, 4], "w": [2, 2, 3, 3, 4, 4],
                      "src": ["a", "b", "a", "c", "a", "b"], "dst": ["b", "c", "b", "a", "c", "a$x$"]})
ARGUMENTS = {
    "line": {"x": "t", "y": ["v", "w"]}, "scatter": {"x": "t", "y": ["v"]}, "stack": {"x": "t", "y": ["v", "w"]},
    "bar": {"x": "src", "y": ["v"]}, "pie": {"x": "src"}, "histogram": {"x": "v"},
    "heatmap": {"x": "src", "y": ["dst"]}, "box": {"x": "src", "y": ["v"]}, "event": {"x": "t", "y": ["src"]},
    "graph": {"x": "src", "y": ["dst"]},
}


@pytest.fixture
def app():
    app = App()
    app.workspace.add("t", FRAME.lazy())
    return app


@pytest.mark.parametrize("kind", KINDS)
def test_each_kind_draws_and_saves(app, tmp_path, kind):
    result = app.run("plot", {"dataset": "t", "kind": kind, **ARGUMENTS[kind]})
    assert result.data["plot"].kind == kind and result.values is None
    target = tmp_path / f"{kind}.png"
    app.run("export_plot", {"path": str(target)})
    assert target.read_bytes().startswith(b"\x89PNG")


def test_a_spike_survives_downsampling():
    values = pl.zeros(1_000_000, dtype=pl.Float64, eager=True).scatter(777_777, 1000.0)
    data = compute(pl.LazyFrame({"v": values}), "line", y=["v"])
    drawn = data.subplots[0].series[0]["y"]
    assert len(drawn) <= 5000 and drawn.max() == 1000.0 and data.downsampled


def test_categories_beyond_the_limit_become_other():
    frame = pl.LazyFrame({"c": [f"c{i}" for i in range(80)], "v": [1] * 80})
    bars = compute(frame, "bar", x="c", y=["v"]).subplots[0].series[0]
    assert len(bars["x"]) == 51 and bars["x"][-1] == "other (30)" and bars["y"][-1] == 30
    assert len(compute(frame, "pie", x="c").subplots[0].series[0]["x"]) == 8


def test_groups_become_subplots():
    assert len(compute(FRAME.lazy(), "line", x="t", y=["v"], group_by="src").subplots) == 3


def test_refusals(app, tmp_path):
    with pytest.raises(ActionError, match="needs a number"):
        app.run("plot", {"dataset": "t", "kind": "line", "y": ["src"]})
    with pytest.raises(ActionError, match="at most 3"):
        app.run("plot", {"dataset": "t", "kind": "scatter", "y": ["t", "v", "w", "v"]})
    with pytest.raises(ActionError, match="first"):
        app.run("export_plot", {"path": str(tmp_path / "a.png")})
    app.run("plot", {"dataset": "t", "kind": "bar", "x": "src"})
    existing = tmp_path / "a.png"
    existing.write_text("keep")
    with pytest.raises(ActionError, match="overwrite"):
        app.run("export_plot", {"path": str(existing)})
    assert existing.read_text() == "keep"
