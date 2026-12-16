"""Generic analysis of any table."""

from frameharness.core import PanelSpec

from . import aggregate, columns, combine, rows, strings, query


def _filters(host):
    from .panel import FilterPanel

    return FilterPanel(host)


def register(api) -> None:
    for part in (rows, columns, aggregate, combine, strings):
        part.register(api)
    query.register(api, rows.DATASET, rows.INTO)
    api.add_prompt("Use query for filtering, new or converted columns, filling or dropping nulls, totals, running "
                   "values, sorting and top-N, with answer_only when the user asks a question and did not ask to "
                   "change the data.")
    api.add_group("columns", "keep or drop columns, rename them, remove duplicate rows",
                  ("select_columns", "rename_columns", "deduplicate"))
    api.add_group("combine", "join or look up rows from another dataset (like VLOOKUP), pivot tables (cross-tabs), unpivot, stack several datasets into one",
                  ("join_datasets", "pivot_table", "unpivot", "concat_datasets"))
    api.add_group("text", "find readable text inside binary data, decode Base64", ("extract_strings", "decode_base64"))
    api.add_panel(PanelSpec("filters", "Filters", "left", _filters))
