"""Generic analysis of any table."""

from frameharness.core import PanelSpec

from . import aggregate, columns, combine, rows, strings


def _filters(host):
    from .panel import FilterPanel

    return FilterPanel(host)


def register(api) -> None:
    for part in (rows, columns, aggregate, combine, strings):
        part.register(api)
    api.add_group("columns", "add, choose and convert columns, fill or drop nulls, rank, running totals",
                  ("select_columns", "rename_columns", "cast_column", "derive_column", "rank_column", "window",
                   "fill_nulls", "drop_nulls", "deduplicate"))
    api.add_group("combine", "group and total, pivot, join (lookups), stack",
                  ("group_aggregate", "pivot_table", "unpivot", "join_datasets", "concat_datasets"))
    api.add_group("text", "readable text and Base64 inside binary data", ("extract_strings", "decode_base64"))
    api.add_panel(PanelSpec("filters", "Filters", "left", _filters))
