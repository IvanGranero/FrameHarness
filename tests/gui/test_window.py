import time

from PyQt6.QtWidgets import QComboBox, QLineEdit, QWidget

from frameharness.gui.forms import ActionDialog


def test_form_filters_like_the_action(app, csv_file, make_window, qapp):
    window = make_window(app)
    window.run_action("open_file", {"path": str(csv_file)})
    window.jobs.wait_idle()
    assert window.model.rowCount() == 4 and window.active_dataset() == "frames"

    dialog = ActionDialog(app.registry.actions["filter_rows"], app.workspace, "frames", window)
    records = dialog.findChild(QWidget, "conditions")
    records.findChild(QComboBox, "column").setCurrentText("name")
    records.findChild(QComboBox, "op").setCurrentText("eq")
    records.findChild(QLineEdit, "value").setText("alpha")
    window.run_action("filter_rows", dialog.values())
    window.jobs.wait_idle()
    assert window.model.rowCount() == 2
    assert [window.model.row_values(i)["id"] for i in range(2)] == [1, 3]


def test_filter_panel_follows_keys(app, csv_file, make_window, qapp):
    window = make_window(app)
    window.run_action("open_file", {"path": str(csv_file)})
    window.jobs.wait_idle()
    panel = window.panels["filters"]
    panel.column.setCurrentText("name")
    window.jobs.wait_idle()
    assert panel.values.topLevelItemCount() == 4  # "(all rows)" and three names

    def select(row):
        panel.values.setCurrentItem(panel.values.topLevelItem(row))
        deadline = time.time() + 5
        while panel._debounce.isActive() and time.time() < deadline:
            qapp.processEvents()
        window.jobs.wait_idle()

    select(1)
    assert window.model.rowCount() == 2 and panel.values.topLevelItemCount() == 4
    select(2)
    assert window.model.rowCount() == 1
    select(0)
    assert window.model.rowCount() == 4


def test_window_without_modules(make_window):
    from frameharness.core import App

    window = make_window(App(entry_points=[]))
    assert window.model.rowCount() == 0 and not window.panels


def test_approval_card(app, csv_file, make_window, qapp):
    from PyQt6.QtWidgets import QPushButton
    from pyharness.testing import ScriptedCall, ScriptedModel, ScriptedReply

    from frameharness.core.agent import ChatAgent

    def factory(approve):
        model = ScriptedModel([ScriptedReply(calls=[ScriptedCall("1", "open_file", {"path": str(csv_file)})]), "Ok."])
        return ChatAgent(app, model, approve=approve)

    window = make_window(app, make_agent=factory)
    for button_name, datasets in (("approval_deny", []), ("approval_allow", ["frames"])):
        window.chat._agent = None
        window.chat.input.setText("open it")
        window.chat.submit()
        deadline = time.time() + 10
        while not window.chat.cards.cards and time.time() < deadline:
            qapp.processEvents()
        next(iter(window.chat.cards.cards.values())).findChild(QPushButton, button_name).click()
        while window.chat.busy and time.time() < deadline:
            qapp.processEvents()
        window.jobs.wait_idle()
        assert app.workspace.names() == datasets


def test_history_shows_steps_and_undoes(app, csv_file, make_window):
    window = make_window(app)
    window.run_action("open_file", {"path": str(csv_file)})
    window.jobs.wait_idle()
    window.run_action("sort_rows", {"dataset": "frames", "keys": [{"column": "length", "descending": True}]})
    window.jobs.wait_idle()
    assert window.history.steps.count() == 2 and window.history.undo.isEnabled()
    assert window.model.row_values(0)["length"] == 9
    window.history.undo.click()
    window.jobs.wait_idle()
    assert window.history.steps.count() == 1 and window.history.redo.isEnabled()
    assert window.model.row_values(0)["length"] == 3


def test_chat_card_for_code_says_when_there_is_no_sandbox(app, make_window, qapp, monkeypatch):
    from PyQt6.QtWidgets import QPushButton
    from pyharness.testing import ScriptedCall, ScriptedModel, ScriptedReply

    from frameharness.core.agent import ChatAgent
    from frameharness.gui import chat_panel

    monkeypatch.setattr(chat_panel, "detect_sandbox", lambda: (False, "bwrap is not installed"))

    def factory(approve):
        model = ScriptedModel([ScriptedReply(calls=[ScriptedCall("1", "run_python", {"code": "print(1)"})]), "Ok."])
        return ChatAgent(app, model, approve=approve)

    window = make_window(app, make_agent=factory)
    window.chat.input.setText("count")
    window.chat.submit()
    deadline = time.time() + 10
    while not window.chat.cards.cards and time.time() < deadline:
        qapp.processEvents()
    card = next(iter(window.chat.cards.cards.values()))
    assert card.request.warning and "WITHOUT a sandbox" in card.request.title
    assert card.request.detail.startswith("There is no sandbox here") and "print(1)" in card.request.detail
    card.findChild(QPushButton, "approval_deny").click()
    while window.chat.busy and time.time() < deadline:
        qapp.processEvents()
