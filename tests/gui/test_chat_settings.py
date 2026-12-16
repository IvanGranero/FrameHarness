import json

from keyring.errors import NoKeyringError

from frameharness.gui import launcher, settings_dialog
from frameharness.gui.settings_dialog import SettingsDialog

CATALOG = {"P": {"base_url": "https://example.invalid/", "api_style": "chat_completions",
                 **{name: {"model_name": name, "input": 1, "output": 2, "cached": 0} for name in ("a", "b")}}}


def window_for(app, make_window, settings, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    make, why = launcher.agent_factory(app, settings)
    return make_window(app, make_agent=make, chat_unavailable=why,
                       configure_chat=lambda: launcher.agent_factory(app, settings))


def test_settings_alone_turn_chat_on_and_off(app, make_window, settings, monkeypatch, tmp_path, private_keyring):
    window = window_for(app, make_window, settings, monkeypatch, tmp_path)
    assert not window.chat.input.isEnabled()
    catalog = tmp_path / "picked.json"
    catalog.write_text(json.dumps(CATALOG))
    dialog = SettingsDialog(window)
    dialog.set_models_file(str(catalog))
    dialog.model.setCurrentText("P/b")
    dialog.api_key.setText("secret-key")
    dialog.accept()
    assert window.chat.input.isEnabled()
    assert settings.value("chat/model") == "P/b" and settings.value("chat/modelsFile") == str(catalog)
    assert list(private_keyring.values()) == ["secret-key"]
    settings.sync()
    assert "secret-key" not in (tmp_path / "settings.ini").read_text()

    again = SettingsDialog(window)
    assert again.api_key.text() == ""  # a stored key is never shown
    again.forget.setChecked(True)
    again.accept()
    assert not window.chat.input.isEnabled() and private_keyring == {}


def test_without_a_keyring_nothing_is_saved(app, make_window, settings, monkeypatch, tmp_path):
    window = window_for(app, make_window, settings, monkeypatch, tmp_path)
    warned = []
    monkeypatch.setattr(settings_dialog.QMessageBox, "warning", lambda *a: warned.append(a[2]))

    def no_keyring(key):
        raise NoKeyringError("none")

    monkeypatch.setattr(settings_dialog, "store_key", no_keyring)
    dialog = SettingsDialog(window)
    dialog.api_key.setText("secret-key")
    dialog.accept()
    assert warned and dialog.result() == 0 and not settings.value("chat/model", "")
