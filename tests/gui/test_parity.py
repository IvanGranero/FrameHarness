import threading
import time

import polars as pl
from PyQt6.QtCore import Qt

from frameharness.core import Action, ActionResult, App, Param, Step
from frameharness.gui.settings_dialog import SettingsDialog


def open_frame(window, app, frame, name="t"):
    app.workspace.add(name, frame.lazy())
    for _ in range(3):
        window.jobs.wait_idle()


def test_huge_frame_fetches_only_shown_pages(app, make_window, qapp):
    window = make_window(app)
    open_frame(window, app, pl.select(n=pl.int_range(0, 5_000_000)))
    assert window.model.rowCount() == 5_000_000
    window.table.scrollToBottom()
    qapp.processEvents()
    window.jobs.wait_idle()
    assert window.model.row_values(4_999_999) == {"n": 4_999_999}
    assert len(set(window.model.fetched)) <= 4


def test_header_click_sorts_and_toggles(app, make_window):
    window = make_window(app)
    open_frame(window, app, pl.DataFrame({"n": [2, 3, 1]}))
    for expected in (1, 3, 1):
        window.table.horizontalHeader().sectionClicked.emit(0)
        window.jobs.wait_idle()
        window.jobs.wait_idle()
        assert window.model.row_values(0)["n"] == expected
        assert len(app.workspace.get("t").steps) == 1


def test_resize_shares_width_and_keeps_hand_sized_columns(app, make_window, qapp):
    window = make_window(app)
    open_frame(window, app, pl.DataFrame({"a": ["x"], "b": ["y"], "c": ["z"]}))
    header = window.table.horizontalHeader()
    header.resizeSection(0, 90)
    before = header.sectionSize(1)
    window.resize(1900, 800)
    qapp.processEvents()
    assert header.sectionSize(0) == 90 and header.sectionSize(1) > before


def test_long_status_text_keeps_panel_widths(app, make_window, qapp):
    window = make_window(app)
    qapp.processEvents()
    before = window.split.sizes()
    window.show_message("a very long message " * 100)
    qapp.processEvents()
    assert window.split.sizes() == before and window.width() == 1400


def test_zoom_persists_in_the_test_settings(app, make_window, settings):
    window = make_window(app)
    window.zoom.zoom_in()
    assert settings.value("ui/zoomPercent", type=int) == 110


def test_counts_and_filter_list_follow_the_data(app, make_window):
    window = make_window(app)
    open_frame(window, app, pl.DataFrame({"n": [1, 1, 2, 3]}))
    panel = window.panels["filters"]
    assert "Total 4 · Showing 4" in window.status.counts.text() and panel.values.topLevelItemCount() == 4
    window.run_action("filter_rows", {"dataset": "t", "conditions": [{"column": "n", "op": "lt", "value": "3"}]})
    for _ in range(3):
        window.jobs.wait_idle()
    assert "Total 4 · Showing 3 (75.0%)" in window.status.counts.text() and panel.values.topLevelItemCount() == 3


def test_search_box_and_palette(app, make_window):
    window = make_window(app)
    open_frame(window, app, pl.DataFrame({"name": ["alpha", "bravo", "charlie"]}))
    box = window.panels["filters"].search
    for text, rows in (("BRA", 1), ("ar", 1), ("", 3)):  # each search replaces the one before; empty clears
        box.setText(text)
        box.returnPressed.emit()
        for _ in range(3):
            window.jobs.wait_idle()
        assert window.model.rowCount() == rows
    labels = [c.label for c in window.commands()]
    assert "Filter rows…" in labels and "Join…" in labels and "Settings…" in labels


def test_settings_dialog_applies(app, make_window, settings):
    window = make_window(app)
    dialog = SettingsDialog(window)
    dialog.send_values.setChecked(False)
    dialog.modules["analysis"].setChecked(False)
    dialog.max_usd.setValue(0.5)
    dialog.accept()
    assert app.settings.send_cell_values is False
    assert settings.value("modules/disabled", type=list) == ["analysis"]
    assert settings.value("chat/maxUsd", type=float) == 0.5


def test_module_failures_are_shown(make_window):
    class Broken:
        name = "broken"

        def load(self):
            raise ImportError("no scapy")

    window = make_window(App(entry_points=[Broken()]))
    assert window.status.failures.isVisible() and "no scapy" in window.status.failures.toolTip()


def test_stop_during_a_slow_tool_commits_nothing(app, make_window, qapp):
    from pyharness.testing import ScriptedCall, ScriptedModel, ScriptedReply

    from frameharness.core.agent import ChatAgent

    started, release = threading.Event(), threading.Event()

    def slow(ctx, dataset):
        started.set()
        release.wait(5)
        ctx.workspace.apply(dataset, Step("slow", {}, lambda lf: lf.head(1)))
        return ActionResult("done", dataset=dataset)

    app.registry.actions["slow"] = Action("slow", "Slow", "Slow.", (Param("dataset", "dataset", "d"),), slow)
    model = ScriptedModel([ScriptedReply(calls=[ScriptedCall("1", "slow", {"dataset": "t"})]), "Done."])
    window = make_window(app, make_agent=lambda approve: ChatAgent(app, model, approve=approve))
    open_frame(window, app, pl.DataFrame({"n": [1, 2]}))
    window.chat.input.setText("go")
    window.chat.submit()
    assert started.wait(5)
    assert window.status.stop.isEnabled()
    window.status.stop.click()
    deadline = time.time() + 10
    while window.chat.busy and time.time() < deadline:
        qapp.processEvents()
    release.set()
    time.sleep(0.3)
    assert app.workspace.get("t").steps == () and not window.chat.busy


def test_plot_panel_shows_a_plot_from_any_caller(app, make_window):
    window = make_window(app)
    open_frame(window, app, pl.DataFrame({"n": [1, 2, 3]}))
    app.run("plot", {"dataset": "t", "kind": "line", "y": ["n"]}, origin="model")
    panel = window.panels["plot"]
    assert panel.figure.axes and window.bottom.currentWidget() is panel
    assert window.center_split.sizes()[1] >= window.center_split.sizes()[0] * 0.6
