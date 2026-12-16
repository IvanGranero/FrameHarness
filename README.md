# FrameHarness

A desktop app to work on tables by chat or by clicking: tables on the left, chat on the right. Open a file, filter,
reshape, join, query and plot it; every change is a step you can undo and export as a Python script. Packet capture
and CAN analysis are included as modules.

## Install

Needs Python 3.12 or newer and Linux for live capture.

```sh
python3 -m venv venv
venv/bin/pip install -r requirements-pyharness.txt
venv/bin/pip install -e ".[all]"
venv/bin/frameharness
```

## Chat (optional)

Everything except chat works without a model. To turn chat on:

1. Copy `models.example.json` to `models.json` (or `~/.config/frameharness/models.json`) and fill in your endpoint.
   `FRAMEHARNESS_MODELS` can point somewhere else.
2. Choose a model with `FRAMEHARNESS_MODEL="Provider/model"` or in **File → Settings**.
3. Put the key in the `FRAMEHARNESS_API_KEY` environment variable. FrameHarness does not read `.env` files.

Model calls cost money. The status bar shows the spend; Settings has a spending limit per message.

**What the model sees:** column names and types, row counts, and small capped samples and summaries. Turn off
"Send cell values" in Settings to send no cell values at all. File names, dataset names and column names are still sent.

**What needs your approval** when the model asks: opening a file, writing a file, saving a plot, removing a dataset
and starting a capture or CAN monitor. The model cannot run Python. Its SQL is limited to one read-only `SELECT` over
your loaded datasets. Text inside your data can try to steer a model; read an approval card before you allow it.

## Working with data

- **Open and export:** CSV, TSV, Parquet, JSON, NDJSON, Excel, pcap/pcapng, CAN logs (`.log`). Export never replaces
  a file unless you say so.
- **Change:** the Data, Dataset and Find menus. A change adds a step (History tab, Undo and Redo) or, if you give a
  new name, a new dataset.
- **Filter quickly:** pick a column in the Filters panel and click a value. Click a column header to sort.
- **SQL:** the SQL tab. The result is a new dataset.
- **Plot:** the Plot menu: line, scatter, stack, bar, pie, histogram, heatmap, box, event and network graph. Large data
  is reduced for drawing, and the panel says when it was.
- **Script:** File → Export script writes `app.run(...)` calls. Run it with the venv's Python. Live captures cannot be
  replayed; save them to a file first.

Shortcuts: Ctrl+K commands, Ctrl+O open, Ctrl+L chat, Ctrl+Z / Ctrl+Shift+Z undo and redo, Ctrl+, settings.

## Packets and CAN

- **Capture** needs one-time setup: see [docs/capture-setup.md](docs/capture-setup.md). Do not run the app as root.
- **CAN monitor** listens on a SocketCAN interface such as `can0` or `vcan0`. It never sends.
- **Decoders** (Data → Decode protocol): `uds`, `doip`, `someip`, `j1939`.

## From Python

```python
from frameharness.core import App

app = App()
app.run("open_file", {"path": "frames.csv"})
app.run("filter_rows", {"dataset": "frames", "conditions": [{"column": "length", "op": "gt", "value": "8"}]})
app.run("export_file", {"dataset": "frames", "path": "long.parquet"})
```

## Modules

Features are modules; switch any of them off in Settings (applies after a restart). To write your own, see
[CONTRIBUTING.md](CONTRIBUTING.md). **A third-party module is ordinary Python that runs with your user's permissions.
Install only modules you trust.**

## Limits

- Stop cannot interrupt a query Polars is already running; its result is thrown away.
- Answers appear whole, not word by word.
- A file opened lazily is read again as you work: do not change it while it is open.
- A live capture or CAN monitor keeps the newest 200,000 frames.

## License

MIT, see [LICENSE](LICENSE).
