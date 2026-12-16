"""Draw ``PlotData`` into a matplotlib figure. Colours follow a fixed, colour-blind-checked order."""

from __future__ import annotations

from dataclasses import dataclass
from math import ceil, sqrt

from matplotlib.collections import LineCollection
from matplotlib.colors import LinearSegmentedColormap
from matplotlib.figure import Figure

from .spec import PlotData


@dataclass(frozen=True)
class Style:
    surface: str
    text: str
    muted: str
    grid: str
    series: tuple[str, ...]
    ramp: tuple[str, str]  # near zero, far from zero


LIGHT = Style("#ffffff", "#191919", "#666666", "#e7e7e7",
              ("#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"),
              ("#cce3fd", "#0e3d7e"))
DARK = Style("#111720", "#efefef", "#9c9c9c", "#2a3542",
             ("#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263"),
             ("#0e3d7e", "#cce3fd"))


def _short(label: str, limit: int = 24) -> str:
    return label if len(label) <= limit else label[: limit - 1] + "…"


def _literal(label: str) -> str:
    """Cell text is shown as written, never read as matplotlib math."""
    return _short(label).replace("$", r"\$")


def render(figure: Figure, data: PlotData, style: Style = LIGHT) -> None:
    figure.clear()
    figure.set_facecolor(style.surface)
    figure.set_layout_engine("constrained")
    count = len(data.subplots)
    columns = ceil(sqrt(count))
    for index, subplot in enumerate(data.subplots):
        axes = figure.add_subplot(ceil(count / columns), columns, index + 1)
        axes.set_facecolor(style.surface)
        axes.tick_params(colors=style.muted, labelcolor=style.muted, length=0)
        for side, spine in axes.spines.items():
            spine.set_visible(side == "bottom")
            spine.set_color(style.muted)
        _draw(figure, axes, data, subplot, style)
        if subplot.title:
            axes.set_title(_literal(subplot.title), color=style.text, fontsize="medium")
        if len(subplot.series) > 1 and data.kind in ("line", "scatter", "stack") and index == 0:
            axes.legend(frameon=False, labelcolor=style.text)
    figure.suptitle(_literal(data.title) if len(data.title) <= 80 else _short(data.title, 80), color=style.text)


def _axis_names(axes, x: str, y: str, style: Style) -> None:
    axes.set_xlabel(_literal(x), color=style.muted)
    axes.set_ylabel(_literal(y), color=style.muted)


def _grid(axes, style: Style, which: str = "y") -> None:
    axes.grid(True, axis=which, color=style.grid, linewidth=0.8)
    axes.set_axisbelow(True)


def _draw(figure, axes, data: PlotData, subplot, style: Style) -> None:
    kind, series, first = data.kind, subplot.series, style.series[0]
    if kind == "line":
        for colour, one in zip(style.series, series):
            axes.plot(one["x"], one["y"], color=colour, linewidth=2, label=_literal(one["label"]))
    elif kind == "scatter":
        for colour, one in zip(style.series, series):
            axes.scatter(one["x"], one["y"], color=colour, s=22, edgecolors=style.surface, linewidths=0.5,
                         label=_literal(one["label"]))
    elif kind == "stack":
        axes.stackplot(series[0]["x"], *(one["y"] for one in series), colors=style.series[: len(series)],
                       labels=[_literal(one["label"]) for one in series], edgecolor=style.surface, linewidth=1)
    if kind in ("line", "scatter", "stack"):
        _grid(axes, style)
        _axis_names(axes, data.x_label, data.y_label if len(series) == 1 else "", style)
        return
    if kind == "bar":
        labels, values = series[0]["x"], series[0]["y"]
        positions = range(len(labels))
        axes.barh(positions, values, color=first, height=0.75, edgecolor=style.surface, linewidth=1)
        axes.set_yticks(positions, [_literal(label) for label in labels])
        axes.invert_yaxis()
        _grid(axes, style, "x")
        _axis_names(axes, data.y_label, data.x_label, style)
    elif kind == "pie":
        labels, values = series[0]["x"], series[0]["y"]
        total = sum(values) or 1
        axes.pie(values, labels=[f"{_literal(n)} ({100 * v / total:.0f}%)" for n, v in zip(labels, values)],
                 colors=style.series[: len(values)], textprops={"color": style.text},
                 wedgeprops={"edgecolor": style.surface, "linewidth": 2}, startangle=90, counterclock=False)
    elif kind == "histogram":
        one = series[0]
        axes.bar(one["x"], one["y"], width=one["width"], align="edge", color=first, edgecolor=style.surface,
                 linewidth=0.5)
        _grid(axes, style)
        _axis_names(axes, data.x_label, data.y_label, style)
    elif kind == "heatmap":
        one = series[0]
        cells = [[float("nan") if v is None else v for v in row] for row in one["z"]]
        image = axes.imshow(cells, aspect="auto", cmap=LinearSegmentedColormap.from_list("ramp", style.ramp))
        axes.set_xticks(range(len(one["x"])), [_literal(n) for n in one["x"]], rotation=90)
        axes.set_yticks(range(len(one["y"])), [_literal(n) for n in one["y"]])
        bar = figure.colorbar(image, ax=axes)
        bar.set_label(_literal(one["label"]), color=style.muted)
        bar.ax.tick_params(colors=style.muted)
        _axis_names(axes, data.x_label, data.y_label, style)
    elif kind == "box":
        ink = {"color": style.text}
        axes.bxp([{**one, "label": _literal(one["label"])} for one in series], patch_artist=True,
                 boxprops={"facecolor": first, "edgecolor": style.surface}, whiskerprops=ink, capprops=ink,
                 medianprops={"color": style.surface, "linewidth": 2},
                 flierprops={"marker": "o", "markersize": 4, "markeredgecolor": first, "markerfacecolor": "none"})
        axes.tick_params(axis="x", rotation=45 if len(series) > 5 else 0)
        _grid(axes, style)
        _axis_names(axes, data.x_label if data.x_label != "row" else "", data.y_label, style)
    elif kind == "event":
        for row, one in enumerate(series):
            axes.plot(one["x"], [row] * len(one["x"]), linestyle="none", marker="|", markersize=10, color=first)
        axes.set_yticks(range(len(series)), [_literal(one["label"]) for one in series])
        axes.invert_yaxis()
        _grid(axes, style, "x")
        _axis_names(axes, data.x_label, data.y_label, style)
    elif kind == "graph":
        _draw_graph(axes, series[0], style)


def _draw_graph(axes, one, style: Style) -> None:
    heaviest = max(w for _, _, w in one["edges"])
    axes.add_collection(LineCollection([(a, b) for a, b, _ in one["edges"]], colors=style.muted, alpha=0.5,
                                       linewidths=[0.5 + 3 * w / heaviest for _, _, w in one["edges"]]))
    # A dot part way along each link shows which end it goes to.
    axes.scatter([a[0] + 0.85 * (b[0] - a[0]) for a, b, _ in one["edges"]],
                 [a[1] + 0.85 * (b[1] - a[1]) for a, b, _ in one["edges"]], color=style.muted, s=10)
    axes.scatter([p[0] for p in one["at"]], [p[1] for p in one["at"]], color=style.series[0], s=80,
                 edgecolors=style.surface, linewidths=2, zorder=3)
    named = sorted(range(len(one["nodes"])), key=lambda i: -one["degree"][i])[:40]
    for i in named:
        axes.annotate(_literal(one["nodes"][i]), one["at"][i], color=style.text, fontsize="small",
                      xytext=(5, 5), textcoords="offset points")
    axes.margins(0.1)
    axes.set_axis_off()
