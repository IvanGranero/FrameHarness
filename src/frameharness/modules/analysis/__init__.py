"""Generic analysis of any table."""

from frameharness.core import PanelSpec

from . import aggregate, columns, combine, rows, sql, strings


def _filters(host):
    from .panel import FilterPanel

    return FilterPanel(host)


def _sql_bar(host):
    from .panel import SqlBar

    return SqlBar(host)


def register(api) -> None:
    for part in (rows, columns, aggregate, combine, strings, sql):
        part.register(api)
    api.add_panel(PanelSpec("filters", "Filters", "left", _filters))
    api.add_panel(PanelSpec("sql", "SQL", "bottom", _sql_bar))
