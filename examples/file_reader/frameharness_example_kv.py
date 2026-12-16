"""Example: a file reader. ``open_file`` then accepts ``.kv`` files: ``key=value`` lines, records split by a blank
line."""

import polars as pl

from frameharness.core import Reader


def read_kv(path, options) -> pl.LazyFrame:
    records, current = [], {}
    for line in [*path.read_text(encoding="utf-8").splitlines(), ""]:
        key, separator, value = line.partition("=")
        if separator:
            current[key.strip()] = value.strip()
        elif not line.strip() and current:
            records.append(current)
            current = {}
    names = dict.fromkeys(name for record in records for name in record)  # in first-seen order
    return pl.LazyFrame({name: [record.get(name) for record in records] for name in names},
                        schema={name: pl.String for name in names})


def register(api) -> None:
    api.add_reader(Reader("kv", (".kv",), read_kv))
