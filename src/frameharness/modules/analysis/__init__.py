"""Generic analysis of any table."""

from frameharness.core import PanelSpec

from . import aggregate, columns, combine, rows, strings


def _filters(host):
    from .panel import FilterPanel

    return FilterPanel(host)


def register(api) -> None:
    for part in (rows, columns, aggregate, combine, strings):
        part.register(api)
    # select_columns, derive_column, group_aggregate and join_datasets are common enough to be always offered.
    api.add_group("columns", "rename or convert columns, fill or drop missing values, remove duplicate rows, rank, "
                  "running totals, moving averages, differences between rows",
                  ("rename_columns", "cast_column", "rank_column", "window", "fill_nulls", "drop_nulls",
                   "deduplicate"))
    api.add_group("combine", "pivot tables (cross-tabs), unpivot, stack several datasets into one",
                  ("pivot_table", "unpivot", "concat_datasets"))
    api.add_group("text", "show bytes as ASCII, find readable text inside binary data, decode Base64",
                  ("add_ascii_column", "extract_strings", "decode_base64"))
    api.add_panel(PanelSpec("filters", "Filters", "left", _filters))
