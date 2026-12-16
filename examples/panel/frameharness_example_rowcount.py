"""Example: a panel. Qt is imported only when the panel is built, so scripts never load it."""

from frameharness.core import PanelSpec


def build(host):
    from PyQt6.QtWidgets import QPlainTextEdit

    view = QPlainTextEdit()
    view.setReadOnly(True)

    def count():
        return "\n".join(f"{name}: {host.dataset(name).row_count():,} rows" for name in host.dataset_names())

    def refresh(*_):
        host.run_in_background(count, view.setPlainText)  # counting can be slow: not on the GUI thread

    host.dataset_changed.connect(refresh)
    host.result.connect(refresh)  # any finished action
    refresh()
    return view


def register(api) -> None:
    api.add_panel(PanelSpec("row_counts", "Row counts", "left", build))
