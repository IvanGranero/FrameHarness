import asyncio
import json
import threading
import time
from dataclasses import replace

import polars as pl
from pyharness import TokenPricing
from pyharness.testing import ScriptedModel

from frameharness.core import ActionResult
from frameharness.core.agent import ChatAgent
from frameharness.core.investigate import Investigation, Limits, Progress
from frameharness.gui import launcher
from frameharness.gui.investigation import scripts_text
from frameharness.gui.settings_dialog import SettingsDialog

from investigation_support import REPORT, call

CATALOG = {"P": {"base_url": "https://example.invalid/", "api_style": "chat_completions",
                 **{name: {"model_name": name, "input": 1, "output": 2, "cached": 0} for name in ("a", "b")}}}


def wait(qapp, condition, seconds=15):
    end = time.monotonic() + seconds
    while not condition():
        qapp.processEvents()
        time.sleep(0.01)
        assert time.monotonic() < end, "timed out"
    qapp.processEvents()


class Rig:
    """A window whose chat and investigation each have their own scripted model."""

    def __init__(self, app, make_window, steps, **options):
        self.chat_model, self.model = ScriptedModel([]), ScriptedModel(steps)
        self.asked = []
        self.options = options
        self.window = make_window(
            app, make_agent=lambda approve: ChatAgent(app, self.chat_model, approve=approve),
            make_investigation=self.make)
        self.panel = self.window.chat

    def make(self, ask):
        self.inv = Investigation(self.panel.app, self.model, ask=ask, sandboxed=True, **self.options)
        return self.inv

    def run(self, qapp, question="what is in it?"):
        self.panel.input.setText(question)
        self.panel.investigate_button.click()
        wait(qapp, lambda: self.panel.busy is False and self.panel._mode == "chat" and hasattr(self, "inv"))

    def text(self):
        return self.panel.view.toPlainText()


def fake_python(app):
    def handler(ctx, code, datasets=None, into=None, timeout_s=60):
        name = ctx.workspace.add(into or "x", pl.LazyFrame({"a": [1]})).name
        return ActionResult("Ran the code", dataset=name, values=[{"output": "ok"}])

    app.registry.actions["run_python"] = replace(app.registry.actions["run_python"], handler=handler)


def test_the_button_is_off_without_chat_and_on_with_it(app, make_window, qapp):
    assert not make_window(app).chat.investigate_button.isEnabled()
    rig = Rig(app, make_window, [REPORT])
    assert rig.panel.investigate_button.isEnabled() and rig.panel.investigate_button.text() == "Investigate"


def test_an_investigation_shows_its_report_and_leaves_the_data_as_it_was(app, make_window, qapp, csv_file):
    app.run("open_file", {"path": str(csv_file), "name": "frames"})
    rig = Rig(app, make_window, [call("query", {"dataset": "frames", "filter": "pl.col('id') > 1"}), REPORT])
    rig.run(qapp)
    text = rig.text()
    assert "Investigate: what is in it?" in text and "## Answer" not in text and "It is a counter." in text
    assert "Datasets made during the investigation were removed" in text
    assert app.workspace.names() == ["frames"] and app.workspace.get("frames").steps == ()
    assert rig.panel.investigate_button.isEnabled() and not rig.panel.busy
    assert rig.chat_model.requests == []  # the chat's model was not used


def test_the_chat_remembers_the_report_once(app, make_window, qapp, csv_file):
    app.run("open_file", {"path": str(csv_file), "name": "frames"})
    rig = Rig(app, make_window, [REPORT])
    rig.run(qapp)
    history = rig.panel._agent.session.history
    assert [m["role"] for m in history] == ["user", "assistant"]
    assert history[0]["content"] == "[Investigation] what is in it?" and history[1]["content"].startswith("## Answer")


def test_scripts_are_asked_once_and_listed_afterwards(app, make_window, qapp, csv_file):
    app.run("open_file", {"path": str(csv_file), "name": "frames"})
    fake_python(app)
    rig = Rig(app, make_window, [call("run_python", {"code": f"print({n})"}, str(n)) for n in (1, 2)] + [REPORT])
    rig.panel.input.setText("look")
    rig.panel.investigate_button.click()
    wait(qapp, lambda: rig.panel.cards.cards)
    (card,) = rig.panel.cards.cards.values()
    assert card.request.title == "Allow this investigation to run scripts in the sandbox?"
    assert card.request.allow_label == "Allow for this investigation" and not card.request.warning
    rig.panel.answer(card.request.token, True)
    wait(qapp, lambda: not rig.panel.busy and rig.panel.scripts_button.isVisible())
    assert "Scripts run in the last investigation (2)" == rig.panel.scripts_button.text()
    assert "print(1)" in scripts_text(rig.panel._last_scripts) and "ran" in scripts_text(rig.panel._last_scripts)
    assert "Allow this investigation" in rig.text()  # what was allowed stays on record


def test_without_a_sandbox_the_card_is_a_warning(app, make_window, qapp, csv_file):
    app.run("open_file", {"path": str(csv_file), "name": "frames"})
    fake_python(app)
    rig = Rig(app, make_window, [call("run_python", {"code": "print(1)"}), REPORT])
    rig.make = lambda ask: setattr(rig, "inv", Investigation(app, rig.model, ask=ask, sandboxed=False)) or rig.inv
    rig.panel._make_investigation = rig.make
    rig.panel.input.setText("look")
    rig.panel.investigate_button.click()
    wait(qapp, lambda: rig.panel.cards.cards)
    (card,) = rig.panel.cards.cards.values()
    assert card.request.warning and card.request.allow_label == "Run this script"
    assert "WITHOUT a sandbox" in card.request.title
    rig.panel.answer(card.request.token, False)
    wait(qapp, lambda: not rig.panel.busy)
    assert [s.outcome for s in rig.inv.scripts] == ["refused"] and "Allow" not in rig.text()[-20:]


def hold_until(released, then):
    async def step(messages, tools):
        while not released.is_set():
            await asyncio.sleep(0.01)
        return then
    return step


def test_stop_once_writes_the_report_from_what_was_found(app, make_window, qapp, csv_file):
    app.run("open_file", {"path": str(csv_file), "name": "frames"})
    released = threading.Event()
    rig = Rig(app, make_window, [call("describe_dataset", {"dataset": "frames"}, "1"),
                                 hold_until(released, call("describe_dataset", {"dataset": "frames"}, "2")), REPORT])
    rig.panel.input.setText("look")
    rig.panel.investigate_button.click()
    wait(qapp, lambda: hasattr(rig, "inv") and rig.inv.progress.calls == 1)
    rig.panel.stop()
    wait(qapp, lambda: "Stopping" in rig.text())
    time.sleep(0.2)  # the request reaches the loop thread before the model replies
    released.set()
    wait(qapp, lambda: not rig.panel.busy)
    assert "It is a counter." in rig.text() and "ended early by Stop" in rig.text()
    assert rig.inv.progress.calls == 1


def test_stop_twice_ends_without_a_report(app, make_window, qapp, csv_file):
    app.run("open_file", {"path": str(csv_file), "name": "frames"})
    released = threading.Event()
    rig = Rig(app, make_window, [call("describe_dataset", {"dataset": "frames"}, "1"),
                                 hold_until(released, call("describe_dataset", {"dataset": "frames"}, "2")), REPORT])
    rig.panel.input.setText("look")
    rig.panel.investigate_button.click()
    wait(qapp, lambda: hasattr(rig, "inv") and rig.inv.progress.calls == 1)
    rig.panel.stop()
    time.sleep(0.2)
    rig.panel.stop()
    wait(qapp, lambda: not rig.panel.busy)
    released.set()
    assert "Stopped. No report was written." in rig.text() and "It is a counter." not in rig.text()
    assert app.workspace.names() == ["frames"]


def test_stop_denies_a_question_that_is_waiting(app, make_window, qapp, csv_file):
    app.run("open_file", {"path": str(csv_file), "name": "frames"})
    fake_python(app)
    rig = Rig(app, make_window, [call("run_python", {"code": "print(1)"}), REPORT])
    rig.panel.input.setText("look")
    rig.panel.investigate_button.click()
    wait(qapp, lambda: rig.panel.cards.cards)
    rig.panel.stop()
    wait(qapp, lambda: not rig.panel.busy)
    assert not rig.panel.cards.cards and [s.outcome for s in rig.inv.scripts] == ["refused"]


def test_the_status_line_is_replaced_not_added_to(app, make_window, qapp):
    rig = Rig(app, make_window, [REPORT])
    panel = rig.panel
    panel._mode = "investigate"
    panel.view.show_thinking()
    panel._investigation = Investigation(app, ScriptedModel([]), ask=lambda r: True, sandboxed=True)
    for number in range(1, 6):
        panel._investigation.progress = Progress(calls=number, action="Search: radio")
        panel._show_event("tool_end", {})
    lines = [line for line in rig.text().splitlines() if line.startswith("Investigating")]
    assert len(lines) == 1 and "5/40 calls" in lines[0] and "elapsed" not in lines[0]
    panel._turn_finished("")
    assert "Investigating" not in rig.text()


def test_cell_values_off_is_said_up_front(app, make_window, qapp, csv_file):
    app.run("open_file", {"path": str(csv_file), "name": "frames"})
    app.settings.send_cell_values = False
    rig = Rig(app, make_window, [REPORT])
    rig.run(qapp)
    assert "Cell values are not sent to the model, so this investigation cannot run code" in rig.text()
    assert "run_python" not in rig.model.requests[0]["tools"]


def test_a_failure_is_shown_and_the_panel_recovers(app, make_window, qapp):
    rig = Rig(app, make_window, [RuntimeError("provider down")])
    rig.run(qapp)
    assert "provider down" in rig.text() or "RuntimeError" in rig.text()
    assert not rig.panel.busy and rig.panel.investigate_button.isEnabled()


# -- the model and limits come from Settings ---------------------------------

def settings_window(app, make_window, settings, monkeypatch, tmp_path, private_keyring):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    catalog = tmp_path / "picked.json"
    catalog.write_text(json.dumps(CATALOG))
    settings.setValue("chat/modelsFile", str(catalog))
    settings.setValue("chat/model", "P/a")
    monkeypatch.setenv("FRAMEHARNESS_API_KEY", "k")
    make, why = launcher.agent_factory(app, settings)
    make_inv, _ = launcher.investigation_factory(app, settings)
    return make_window(app, make_agent=make, chat_unavailable=why, make_investigation=make_inv,
                       configure_chat=lambda: launcher.agent_factory(app, settings),
                       configure_investigation=lambda: launcher.investigation_factory(app, settings))


def test_investigations_use_their_own_model_and_limits(app, make_window, settings, monkeypatch, tmp_path,
                                                       private_keyring):
    window = settings_window(app, make_window, settings, monkeypatch, tmp_path, private_keyring)
    used = []

    def fake_client(path, reference, key):
        used.append(reference)
        return ScriptedModel([]), TokenPricing(input=1, output=2)

    monkeypatch.setattr(launcher, "build_client", fake_client)
    assert window.chat.investigate_button.isEnabled()
    dialog = SettingsDialog(window)
    assert [dialog.inv_model.itemText(i) for i in range(dialog.inv_model.count())] == ["Same as chat", "P/a", "P/b"]
    dialog.inv_model.setCurrentIndex(dialog.inv_model.findData("P/b"))
    dialog.inv_calls.setValue(7)
    dialog.inv_minutes.setValue(3)
    dialog.inv_usd.setValue(0.25)
    dialog.accept()
    inv = window.chat._make_investigation(lambda request: True)
    assert used == ["P/b"] and inv.limits == Limits(max_tool_calls=7, minutes=3.0, max_usd=0.25)
    assert inv.priced and inv.session.policy.max_usd == 0.25 and inv.session.policy.max_tool_calls == 7

    again = SettingsDialog(window)  # shows what was saved, and "Same as chat" by default
    assert (again.inv_model.currentData(), again.inv_calls.value()) == ("P/b", 7)
    again.inv_model.setCurrentIndex(0)
    again.inv_usd.setValue(0)
    again.accept()
    inv = window.chat._make_investigation(lambda request: True)
    assert used[-1] == "P/a" and inv.limits.max_usd is None and inv.session.policy.max_usd is None


def test_a_model_without_prices_has_no_spending_limit(app, make_window, settings, monkeypatch, tmp_path,
                                                      private_keyring):
    window = settings_window(app, make_window, settings, monkeypatch, tmp_path, private_keyring)
    monkeypatch.setattr(launcher, "build_client", lambda *a: (ScriptedModel([]), TokenPricing()))
    inv = window.chat._make_investigation(lambda request: True)
    assert not inv.priced and inv.session.policy.max_usd is None


def test_without_chat_settings_there_is_no_investigation(app, settings, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    make, why = launcher.investigation_factory(app, settings)
    assert make is None and "Settings" in why
