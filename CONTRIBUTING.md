# Contributing

A new feature is a module: it needs no change to `core` or `gui`.

**A third-party module is ordinary Python and runs with the user's permissions.** There is no sandbox.

## Layout

| Layer | What it holds | May import |
|---|---|---|
| `frameharness.core` | datasets and history, actions, module loading, chat wiring. No Qt, no protocols | Polars, PyHarness |
| `frameharness.modules.*` | every feature, including the built-in ones | `frameharness.core`, itself; `panel*.py` also `frameharness.gui.extension` |
| `frameharness.gui` | the window | `core` |

One **action** is defined once and used by the chat (as a tool), the menus (as a form) and scripts (`app.run`).

## Write a module

A package with a `register(api)` function and an entry point:

```toml
[project.entry-points."frameharness.modules"]
my_module = "my_module:register"
```

Install it into the same venv (`pip install -e path/to/it`) and restart. If it fails to load, the app still starts and
shows why in the status bar. Start from [examples/](examples/):

| Example | Adds |
|---|---|
| `action_module` | an action |
| `file_reader` | a format for `open_file` |
| `protocol_decoder` | a decoder for `apply_decoder` |
| `panel` | a panel in the window |

## The API

`register(api)` can call `add_group`, `add_action`, `add_reader`, `add_writer`, `add_panel`, `add_prompt` (a line for the model's
instructions) and `contribute(kind, name, item)` to offer something to another module.

**Tool groups.** `add_group(name, about, actions, columns=())` keeps actions out of the model's tool list until it
loads the group, or a dataset has all of `columns`. Actions in no group are always offered, so group anything that is
not needed for most requests. `Action(for_model=False)` never offers one.

**Actions.** `handler(ctx, **arguments)` returns an `ActionResult`. Parameter kinds: `str int float bool scalar
dataset column columns path enum strings scalars objects`. Arguments are checked before the handler runs.

- Change data with `ctx.workspace.apply(dataset, Step(...), into=into)`. Keep the step's function lazy.
- `effects` is `{"read"}` by default. Declare `write`, `network` or `destructive` and the user is asked before the
  model can run it. Declare them honestly: this is the only thing that asks.
- `ctx.allow` holds what the caller granted this call by name (`App.run(..., allow=...)`). Only a caller that asks the
  user first passes anything; `run_python` runs without a sandbox only for `"unsandboxed_code"`. `App.run` also takes
  `log=False` (keep the call out of the exported script) and `changes=[]` (filled with what the call added, changed,
  renamed or removed).
- `message` and `values` go to the model. Never put cell values in `message` or in an error. `values` are withheld
  when the user turns cell values off; `data` goes only to the GUI.
- Set `needs_cell_values=True` if the result would put values into column names.
- Never `eval` or `exec` user or model text.
- Long work: call `ctx.progress(...)` or `ctx.check_cancelled()` so Stop can end it.

**Readers and writers.** Give each a `title` ("CAN logs"): file dialogs list it. `read(path, options)` returns a `LazyFrame`; `options["progress"](text)` reports progress
and `options["note"](text)` adds a remark to the result (no cell values). `write(lazy_frame, path)` writes the file.
`path` is a temporary name with the same extension.

**Live rows.** Add a dataset with `appendable=True`, then `ctx.spawn(name, target)`; in `target(stop)` call
`workspace.append(name, frame, max_rows=N)` in batches until `stop` is set. See `modules/can/monitor.py`.

**Decoders.** `contribute("decoder", name, {"title", "inputs", "output", "decode"})`; `decode(row)` returns a dict
matching `output`, or `None`. `"optional"` may list extra input columns.

**Panels.** `PanelSpec(id, title, area, factory)` with area `left`, `bottom` or `tab` (bottom, given more room).
`factory(host)` returns a QWidget. `host` has `run_action`, `active_dataset`, `dataset`, `dataset_names`,
`selected_row`, `contributions`, `run_in_background`, `show_panel` and the signals `dataset_changed`,
`selection_changed`, `result`. Change data only through actions, and keep slow work off the GUI thread.

The API is young and may still change.

## Tests

```sh
venv/bin/pip install -e ".[all,dev]"
venv/bin/python scripts/check_layers.py
QT_QPA_PLATFORM=offscreen venv/bin/python -m pytest -q
```

Tests run offline: use `pyharness.testing.ScriptedModel` for chat.

**Measuring Investigate.** `tests/investigation_cases.py` holds seven cases with known answers (generated CAN logs and a
CSV), deterministic checks and a runner; the offline tests prove the data holds the answers and that the scorer accepts
a good report and rejects a bad one. To measure a real model (this **costs money**, so it needs `--confirm-cost`):

```sh
venv/bin/python scripts/eval_investigation.py --list
FRAMEHARNESS_API_KEY=... venv/bin/python scripts/eval_investigation.py --model Provider/model --runs 3 --confirm-cost
```

Several `--model` options compare models on the same cases; results go to `eval_results/` (JSON per run and a
`summary.md`). The key comes only from the environment. Never use the real `QSettings` or interfaces.
