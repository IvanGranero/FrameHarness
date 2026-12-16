"""Plots of any table: the ``plot`` and ``export_plot`` actions and a panel that shows the latest one."""

import os
import tempfile
from pathlib import Path

from matplotlib.figure import Figure

from frameharness.core import Action, ActionError, ActionResult, PanelSpec, Param

from .render import render
from .spec import AGGREGATES, KINDS, compute

FORMATS = ("png", "svg", "pdf")


def _panel(host):
    from .panel import PlotPanel

    return PlotPanel(host)


def register(api) -> None:
    last = {}  # the plot export_plot saves

    def plot(ctx, dataset, kind, x=None, y=None, agg=None, group_by=None, top_n=None, bins=50) -> ActionResult:
        data = compute(ctx.workspace.get(dataset).lazy(), kind, x, y, agg, group_by, top_n, bins)
        ctx.check_cancelled()
        last["plot"] = data
        note = f" ({'; '.join(data.notes)})" if data.notes else ""
        return ActionResult(f"Drew the {kind} plot{note}; it is shown in the Plot panel", data={"plot": data})

    def export_plot(ctx, path, overwrite=False) -> ActionResult:
        if "plot" not in last:
            raise ActionError("Draw a plot first")
        target = Path(path).expanduser()
        kind = target.suffix.lstrip(".").lower()
        if kind not in FORMATS:
            raise ActionError(f"The file name must end in .{', .'.join(FORMATS)}")
        if target.exists() and not overwrite:
            raise ActionError(f"{target} exists; set overwrite to replace it")
        figure = Figure(figsize=(11, 7), dpi=150)
        render(figure, last["plot"])
        handle, partial = tempfile.mkstemp(dir=target.parent, suffix=".partial")
        os.close(handle)
        try:
            figure.savefig(partial, format=kind, facecolor=figure.get_facecolor())
            os.replace(partial, target)
        finally:
            Path(partial).unlink(missing_ok=True)
        return ActionResult(f"Saved the plot to {target}")

    api.add_action(Action(
        "plot", "Plot", "Draw a chart of a dataset in the Plot panel. line/scatter/stack: y numbers over x (row "
        "number if omitted). bar/pie: x categories, count or an aggregate of y. histogram: numbers in x. heatmap: "
        "x and y categories, an optional second y as value. box: y numbers, optionally per x category. event: x "
        "times, optionally one row per y value. graph: links from x to y.",
        (Param("dataset", "dataset", "Dataset"),
         Param("kind", "enum", "Kind of plot", choices=KINDS),
         Param("x", "column", "x column", required=False),
         Param("y", "columns", "y column(s)", required=False),
         Param("agg", "enum", "Aggregate for bar, pie and heatmap", required=False, choices=AGGREGATES),
         Param("group_by", "column", "One small plot per value (line, scatter, stack, histogram)", required=False),
         Param("top_n", "int", "Most categories to show in a bar or pie plot", required=False),
         Param("bins", "int", "Histogram bins", required=False, default=50)),
        plot, menu="Plot"))
    api.add_action(Action(
        "export_plot", "Save plot", "Save the latest plot as a .png, .svg or .pdf file.",
        (Param("path", "path", "File to write"),
         Param("overwrite", "bool", "Replace an existing file", required=False, default=False)),
        export_plot, effects=frozenset({"write"}), menu="Plot"))
    api.add_group("manage", "rename or remove a dataset, redo, save data, a script or a chart to a file",
                  ("export_plot",))
    api.add_panel(PanelSpec("plot", "Plot", "tab", _panel))
