"""What to draw, computed in Polars and reduced to a drawable size. Nothing here touches matplotlib or Qt."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import polars as pl

from frameharness.core import ActionError

MAX_POINTS = 5000
MAX_GROUPS = 20
MAX_BARS = 50
MAX_SLICES = 7
MAX_EDGES = 300
MAX_SERIES = 8  # one fixed colour each, never repeated
MAX_SCATTER_SERIES = 3  # more overlaid point colours cannot be told apart
MAX_HEAT = 50
MAX_BOXES = 20
MAX_FLIERS = 100
MAX_EVENT_ROWS = 30
KINDS = ("line", "scatter", "stack", "bar", "pie", "histogram", "heatmap", "box", "event", "graph")
GROUPABLE = ("line", "scatter", "stack", "histogram")
AGGREGATES = ("count", "sum", "mean", "min", "max", "median")


@dataclass
class Subplot:
    title: str
    series: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class PlotData:
    kind: str
    title: str
    x_label: str
    y_label: str
    subplots: list[Subplot]
    notes: list[str] = field(default_factory=list)  # about reductions; never quotes cell values

    @property
    def downsampled(self) -> bool:
        return bool(self.notes)


def _category(schema: pl.Schema, name: str) -> pl.Expr:
    dtype = schema[name]
    if dtype.is_nested():
        raise ActionError(f"Column {name} holds lists or structs, which cannot be used as categories")
    expr = pl.col(name).bin.encode("hex") if dtype == pl.Binary else pl.col(name).cast(pl.String)
    return expr.fill_null("(null)")


def _numeric(schema: pl.Schema, name: str, *, temporal: bool = False) -> pl.Expr:
    """``name`` as numbers; infinities and NaN become null. With ``temporal``, dates and times stay as they are."""
    dtype = schema[name]
    if dtype == pl.Duration:
        return pl.col(name).dt.total_microseconds() / 1e6
    if temporal and dtype in (pl.Date, pl.Datetime):
        return pl.col(name)
    if not dtype.is_numeric():
        raise ActionError(f"Column {name} is {dtype}; this plot needs a number there")
    expr = pl.col(name).cast(pl.Float64)
    return pl.when(expr.is_finite()).then(expr)


def _need(value: Any, what: str) -> Any:
    if not value:
        raise ActionError(f"This plot needs {what}")
    return value


def min_max(frame: pl.DataFrame, columns: list[str], limit: int = MAX_POINTS) -> pl.DataFrame:
    """At most about ``limit`` rows, keeping each bucket's lowest and highest value so that spikes survive."""
    if frame.height <= limit:
        return frame
    buckets = max(1, limit // (2 * len(columns)))
    picks = [pl.col("_i").get(function(pl.col(column))).alias(f"{end}{index}")
             for index, column in enumerate(columns)
             for end, function in (("low", pl.Expr.arg_min), ("high", pl.Expr.arg_max))]
    kept = (frame.with_row_index("_i")
            .group_by((pl.col("_i").cast(pl.UInt64) * buckets // frame.height).alias("_bucket"))
            .agg(picks).drop("_bucket").unpivot()["value"].drop_nulls().unique().sort())
    return frame[kept]


def _top(frame: pl.DataFrame, column: str, limit: int) -> list[str]:
    """The most frequent values of ``column``, most frequent first."""
    return frame.group_by(column).len().sort("len", column, descending=[True, False]).head(limit)[column].to_list()


def _series_plot(lf, schema, data: PlotData, x, ys, group_by) -> None:
    """line, scatter and stack."""
    _need(ys, "one or more y columns")
    limit = MAX_SCATTER_SERIES if data.kind == "scatter" else MAX_SERIES
    if len(ys) > limit:
        raise ActionError(f"A {data.kind} plot shows at most {limit} y columns; group or plot them separately")
    x_expr = _numeric(schema, x, temporal=True) if x else pl.int_range(pl.len())
    columns = [x_expr.alias("_x"), *(_numeric(schema, y).alias(f"_y{i}") for i, y in enumerate(ys))]
    if group_by:
        columns.append(_category(schema, group_by).alias("_g"))
    frame = lf.select(columns).drop_nulls("_x").collect()
    if data.kind != "scatter" and x:
        frame = frame.sort("_x", maintain_order=True)
    reduced = False
    for title, part in _groups(frame, group_by, data.notes):
        subplot = Subplot(title)
        if data.kind == "stack":
            values = [f"_y{i}" for i in range(len(ys))]
            filled = part.with_columns(pl.col(values).fill_null(0.0))
            kept = min_max(filled, values)
            reduced |= kept.height < filled.height
            subplot.series = [{"label": y, "x": kept["_x"].to_numpy(), "y": kept[f"_y{i}"].to_numpy()}
                              for i, y in enumerate(ys)]
        else:
            for i, y in enumerate(ys):
                points = part.select("_x", f"_y{i}").drop_nulls()
                kept = min_max(points, [f"_y{i}"])
                reduced |= kept.height < points.height
                subplot.series.append({"label": y, "x": kept["_x"].to_numpy(), "y": kept[f"_y{i}"].to_numpy()})
        data.subplots.append(subplot)
    if reduced:
        data.notes.append("points reduced to the lowest and highest of each interval")


def _groups(frame: pl.DataFrame, group_by: str | None, notes: list[str]):
    if not group_by:
        yield "", frame
        return
    names = _top(frame, "_g", MAX_GROUPS)
    total = frame["_g"].n_unique()
    if total > len(names):
        notes.append(f"showing the {len(names)} largest of {total} groups")
    for name in names:
        yield name, frame.filter(pl.col("_g") == name)


def _shares(lf, schema, data: PlotData, x, ys, agg, top_n) -> None:
    """bar and pie."""
    _need(x, "an x column of categories")
    agg = agg or ("sum" if ys else "count")
    if agg != "count":
        _need(ys, f"a y column to {agg}")
    columns = [_category(schema, x).alias("_x")]
    if agg != "count":
        columns.append(_numeric(schema, ys[0]).alias("_y"))
    frame = lf.select(columns).collect()
    value = pl.len() if agg == "count" else getattr(pl.col("_y"), agg)()
    grouped = frame.group_by("_x").agg(value.alias("v")).drop_nulls("v").sort("v", "_x", descending=[True, False])
    limit = min(top_n or MAX_BARS, MAX_BARS if data.kind == "bar" else MAX_SLICES)
    labels, values = grouped["_x"].head(limit).to_list(), grouped["v"].head(limit).to_list()
    if grouped.height > limit:
        rest = frame.filter(~pl.col("_x").is_in(labels)).select(value.alias("v"))["v"][0]
        labels.append(f"other ({grouped.height - limit})")
        values.append(rest)
        data.notes.append(f"the smallest {grouped.height - limit} categories are combined as 'other'")
    if data.kind == "pie" and any(v < 0 for v in values):
        raise ActionError("A pie chart cannot show negative values; use a bar chart")
    data.y_label = "count" if agg == "count" else f"{agg} of {ys[0]}"
    data.subplots.append(Subplot("", [{"label": data.y_label, "x": labels, "y": values}]))


def _histogram(lf, schema, data: PlotData, x, group_by, bins) -> None:
    _need(x, "an x column of numbers")
    columns = [_numeric(schema, x).alias("_x")]
    if group_by:
        columns.append(_category(schema, group_by).alias("_g"))
    frame = lf.select(columns).drop_nulls("_x").collect()
    if not frame.height:
        raise ActionError(f"Column {x} has no numbers to count")
    bins = max(1, min(bins, 500))
    low, high = frame["_x"].min(), frame["_x"].max()
    width = (high - low) / bins or 1.0
    bucket = ((pl.col("_x") - low) / width).floor().cast(pl.Int64).clip(0, bins - 1).alias("_b")
    for title, part in _groups(frame, group_by, data.notes):
        counts = [0] * bins
        for index, count in part.group_by(bucket).len().iter_rows():
            counts[index] = count
        data.subplots.append(Subplot(title, [{"label": "count", "x": [low + i * width for i in range(bins)],
                                              "y": counts, "width": width}]))
    data.y_label = "count"


def _heatmap(lf, schema, data: PlotData, x, ys, agg) -> None:
    _need(x and ys, "an x column and a y column of categories (a second y column is the value)")
    agg = agg or ("sum" if len(ys) > 1 else "count")
    if agg != "count" and len(ys) < 2:
        raise ActionError(f"To {agg}, give a second y column holding the values")
    columns = [_category(schema, x).alias("_x"), _category(schema, ys[0]).alias("_y")]
    if agg != "count":
        columns.append(_numeric(schema, ys[1]).alias("_v"))
    frame = lf.select(columns).collect()
    across, down = _top(frame, "_x", MAX_HEAT), _top(frame, "_y", MAX_HEAT)
    if frame["_x"].n_unique() > len(across) or frame["_y"].n_unique() > len(down):
        data.notes.append(f"showing the {MAX_HEAT} most frequent categories of each side")
    value = pl.len() if agg == "count" else getattr(pl.col("_v"), agg)()
    cells = frame.filter(pl.col("_x").is_in(across) & pl.col("_y").is_in(down)).group_by("_x", "_y").agg(value.alias("v"))
    matrix = [[None] * len(across) for _ in down]
    column_of, row_of = {n: i for i, n in enumerate(across)}, {n: i for i, n in enumerate(down)}
    for a, b, v in cells.iter_rows():
        matrix[row_of[b]][column_of[a]] = v
    data.y_label = ys[0]
    data.subplots.append(Subplot("", [{"label": "count" if agg == "count" else f"{agg} of {ys[1]}",
                                       "x": across, "y": down, "z": matrix}]))


def _box_stats(values: pl.Series, label: str) -> dict[str, Any]:
    q1, median, q3 = (values.quantile(q, "linear") for q in (0.25, 0.5, 0.75))
    reach = 1.5 * (q3 - q1)
    inside = values.filter((values >= q1 - reach) & (values <= q3 + reach))
    outside = values.filter((values < q1 - reach) | (values > q3 + reach))
    if outside.len() > MAX_FLIERS:  # the farthest ones
        outside = outside.gather((outside - median).abs().arg_sort(descending=True).head(MAX_FLIERS))
    return {"label": label, "q1": q1, "med": median, "q3": q3, "whislo": inside.min(), "whishi": inside.max(),
            "fliers": outside.to_list()}


def _box(lf, schema, data: PlotData, x, ys) -> None:
    _need(ys, "one or more y columns of numbers")
    stats = []
    if x:
        if len(ys) > 1:
            raise ActionError("With x categories a box plot takes one y column")
        frame = lf.select(_category(schema, x).alias("_x"), _numeric(schema, ys[0]).alias("_y")).drop_nulls().collect()
        names = _top(frame, "_x", MAX_BOXES)
        if frame["_x"].n_unique() > len(names):
            data.notes.append(f"showing the {MAX_BOXES} most frequent categories")
        stats = [_box_stats(frame.filter(pl.col("_x") == n)["_y"], n) for n in names]
    else:
        frame = lf.select(_numeric(schema, y).alias(f"_y{i}") for i, y in enumerate(ys)).collect()
        stats = [_box_stats(frame[f"_y{i}"].drop_nulls(), y) for i, y in enumerate(ys)
                 if frame[f"_y{i}"].drop_nulls().len()]
    if not stats:
        raise ActionError("There are no numbers to summarise")
    data.y_label = ", ".join(ys)
    data.subplots.append(Subplot("", stats))


def _event(lf, schema, data: PlotData, x, ys) -> None:
    _need(x, "an x column holding when each event happened")
    columns = [_numeric(schema, x, temporal=True).alias("_x"),
               (_category(schema, ys[0]) if ys else pl.lit("events")).alias("_g")]
    frame = lf.select(columns).drop_nulls("_x").collect()
    names = _top(frame, "_g", MAX_EVENT_ROWS)
    if frame.height and frame["_g"].n_unique() > len(names):
        data.notes.append(f"showing the {MAX_EVENT_ROWS} most frequent rows")
        frame = frame.filter(pl.col("_g").is_in(names))
    if frame.height > MAX_POINTS:
        frame = frame.gather_every(-(-frame.height // MAX_POINTS))
        data.notes.append("showing an even sample of the events")
    data.y_label = ys[0] if ys else ""
    data.subplots.append(Subplot("", [{"label": n, "x": frame.filter(pl.col("_g") == n)["_x"].to_numpy()}
                                      for n in names]))


def _graph(lf, schema, data: PlotData, x, ys) -> None:
    _need(x and ys, "an x column (source) and a y column (destination)")
    import networkx as nx

    edges = (lf.select(_category(schema, x).alias("_a"), _category(schema, ys[0]).alias("_b"))
             .group_by("_a", "_b").len().sort("len", "_a", "_b", descending=[True, False, False]).collect())
    if edges.height > MAX_EDGES:
        data.notes.append(f"showing the {MAX_EDGES} busiest of {edges.height} links")
        edges = edges.head(MAX_EDGES)
    graph = nx.DiGraph()
    graph.add_weighted_edges_from(edges.iter_rows())
    # Spring layout needs SciPy from 500 nodes on.
    places = nx.spring_layout(graph, seed=1) if len(graph) < 500 else nx.circular_layout(graph)
    nodes = list(graph)
    data.y_label = ys[0]
    data.subplots.append(Subplot("", [{
        "label": "links", "nodes": nodes, "at": [tuple(places[n]) for n in nodes],
        "degree": [graph.degree(n) for n in nodes],
        "edges": [(tuple(places[a]), tuple(places[b]), w) for a, b, w in edges.iter_rows()]}]))


def compute(lf: pl.LazyFrame, kind: str, x: str | None = None, y: list[str] | None = None, agg: str | None = None,
            group_by: str | None = None, top_n: int | None = None, bins: int = 50) -> PlotData:
    schema = lf.collect_schema()
    y = list(y or [])
    if group_by and kind not in GROUPABLE:
        raise ActionError(f"group_by works with {', '.join(GROUPABLE)} plots")
    if top_n is not None and top_n < 1:
        raise ActionError("top_n must be at least 1")
    names = ", ".join(y)
    title = {"histogram": f"Histogram of {x}", "graph": f"{x} → {names}", "event": f"Events over {x}"}.get(
        kind, f"{names or 'count'} by {x}" if x else names)
    data = PlotData(kind, title, x or "row", names, [])
    if kind in ("line", "scatter", "stack"):
        _series_plot(lf, schema, data, x, y, group_by)
    elif kind in ("bar", "pie"):
        _shares(lf, schema, data, x, y, agg, top_n)
    elif kind == "histogram":
        _histogram(lf, schema, data, x, group_by, bins)
    elif kind == "heatmap":
        _heatmap(lf, schema, data, x, y, agg)
    elif kind == "box":
        _box(lf, schema, data, x, y)
    elif kind == "event":
        _event(lf, schema, data, x, y)
    elif kind == "graph":
        _graph(lf, schema, data, x, y)
    else:
        raise ActionError(f"Unknown plot kind {kind}")
    if not data.subplots:
        raise ActionError("There is nothing to plot")
    return data
