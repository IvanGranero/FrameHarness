"""Generic analysis of any table."""

from frameharness.core import PanelSpec

from . import rows


def _filters(host):
    from .panel import FilterPanel

    return FilterPanel(host)


def register(api) -> None:
    rows.register(api)
    api.add_panel(PanelSpec("filters", "Filters", "left", _filters))
