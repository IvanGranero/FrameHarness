"""Start the desktop app. A model is optional: without one everything but the chat works."""

from __future__ import annotations

import logging
import os
import sys
from dataclasses import replace
from pathlib import Path

from PyQt6.QtCore import QSettings
from PyQt6.QtWidgets import QApplication
from pyharness import load_catalog

from frameharness.core import App, CoreSettings
from frameharness.core.agent import DEFAULT_POLICY, ChatAgent, build_client
from frameharness.core.investigate import Investigation, Limits

from .keys import stored_key
from .window import MainWindow


def models_path(settings: QSettings) -> Path | None:
    """The model catalog: ``FRAMEHARNESS_MODELS``, the file picked in Settings, or a ``models.json`` found."""
    candidates = [os.environ.get("FRAMEHARNESS_MODELS"), settings.value("chat/modelsFile", "", type=str),
                  "models.json", Path.home() / ".config" / "frameharness" / "models.json"]
    return next((Path(c) for c in candidates if c and Path(c).is_file()), None)


def agent_factory(app: App, settings: QSettings):
    """``(make_agent, "")``, or ``(None, why chat is off)``. Asked again when Settings change."""
    path = models_path(settings)
    try:
        names = list(load_catalog(path)) if path else []
    except ValueError as error:
        return None, f"Chat is off: {error}. Everything else works."
    reference = os.environ.get("FRAMEHARNESS_MODEL") or settings.value("chat/model", "", type=str)
    if reference not in names and len(names) == 1:
        reference = names[0]
    key = os.environ.get("FRAMEHARNESS_API_KEY") or stored_key()
    missing = [what for what, value in (("a models file", path), ("a model", reference in names or not path),
                                        ("an API key", key)) if not value]
    if missing:
        return None, f"Chat is off: choose {', '.join(missing)} in File → Settings. Everything else works."

    def make_agent(approve):
        client, pricing = build_client(path, reference, key)
        limit = settings.value("chat/maxUsd", 0.0, type=float)
        policy = replace(DEFAULT_POLICY, max_usd=limit or None)
        return ChatAgent(app, client, approve=approve, pricing=pricing, policy=policy)

    return make_agent, ""


def investigation_limits(settings: QSettings) -> Limits:
    usd = settings.value("investigate/maxUsd", 1.0, type=float)
    return Limits(max_tool_calls=settings.value("investigate/maxCalls", 40, type=int),
                  minutes=settings.value("investigate/minutes", 10.0, type=float), max_usd=usd or None)


def investigation_factory(app: App, settings: QSettings):
    """``(make_investigation, "")``, or ``(None, why not)``. It uses the chat's models file and key, and its own model
    (Settings → Investigations) or, by default, the chat's. Asked again when Settings change."""
    path = models_path(settings)
    try:
        catalog = load_catalog(path) if path else {}
    except ValueError as error:
        return None, str(error)
    chat = os.environ.get("FRAMEHARNESS_MODEL") or settings.value("chat/model", "", type=str)
    if chat not in catalog and len(catalog) == 1:
        chat = next(iter(catalog))
    reference = settings.value("investigate/model", "", type=str) or chat
    key = os.environ.get("FRAMEHARNESS_API_KEY") or stored_key()
    if not (path and reference in catalog and key):
        return None, "choose a models file, a model and an API key in File → Settings"

    def make_investigation(ask):
        client, pricing = build_client(path, reference, key)
        priced = pricing if (pricing.input or pricing.output) else None  # no prices: no spending limit to enforce
        return Investigation(app, client, ask=ask, pricing=priced, limits=investigation_limits(settings),
                             context_window=catalog[reference].capabilities.context_window)

    return make_investigation, ""


def load_settings(settings: QSettings) -> CoreSettings:
    return CoreSettings(
        send_cell_values=settings.value("privacy/sendCellValues", True, type=bool),
        disabled_modules=tuple(settings.value("modules/disabled", [], type=list)),
    )


def main() -> None:
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    application = QApplication(sys.argv)
    settings = QSettings("IvanGranero", "FrameHarness")
    app = App(settings=load_settings(settings))
    make_agent, why = agent_factory(app, settings)
    window = MainWindow(app, settings, make_agent=make_agent, chat_unavailable=why,
                        configure_chat=lambda: agent_factory(app, settings),
                        make_investigation=investigation_factory(app, settings)[0],
                        configure_investigation=lambda: investigation_factory(app, settings))
    window.show()
    sys.exit(application.exec())


if __name__ == "__main__":
    main()
