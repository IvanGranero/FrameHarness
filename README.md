# FrameHarness

A desktop app to work on tables by chat or by clicking: tables on the left, chat on the right. Open a file, filter,
reshape, join and plot it; every change is a step you can undo and export as a Python script. Packet capture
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

1. Copy `models.example.json` to `models.json` and fill in your endpoint.
2. In **File → Settings**, choose that file and a model, and type your API key. Chat turns on at once.

The key is kept in the system keyring, never in a settings file. For scripted setups, `FRAMEHARNESS_MODELS` (a file
path), `FRAMEHARNESS_MODEL` and `FRAMEHARNESS_API_KEY` override Settings. Without a picked file, `models.json` is
looked for in the folder you start from, then in `~/.config/frameharness/`. FrameHarness does not read `.env` files.

Model calls cost money. The status bar shows the spend; Settings has a spending limit per message.

**What the model sees:** column names and types, row counts, and small capped samples and summaries. Turn off
"Send cell values" in Settings to send no cell values at all. File names, dataset names and column names are still sent.

**Python the model writes** runs only after you approve it, in a
[bubblewrap](https://github.com/containers/bubblewrap) sandbox (`sudo apt install bubblewrap`): no network, none of your
files or environment variables, and only copies of the datasets it names. Without a sandbox, chat and Investigate
ask before every script and it then runs with your permissions, your environment variables included, so read it (on
Ubuntu 24.04 and later it may need a one-time fix: [docs/sandbox-setup.md](docs/sandbox-setup.md)). It is not
offered when cell values are not sent. Nothing the model writes runs inside the app itself.

**Investigate** (the button next to Send) is for open questions, such as "does this identifier carry text?". It
forms guesses, tests them on your data with queries and short scripts, drops or refines them, and ends with a report:
the answer, findings with their numbers, confidence, what was ruled out and how, what is still unknown and what would
settle it. "I could not determine this" is a valid result, and what the model knows from memory is marked unverified.
It never changes your data: anything it makes is a new `investigation_…` dataset, deleted when it ends, so the report
is what stays (and what a follow-up chat message can use). It has only the tools that read, and `run_python`.
The model, the most tool calls, minutes and spending (Settings → Investigate) are its own; one line shows where it is,
Stop writes the report from what was found so far, and a second Stop ends it without one. Code asks once for the whole
investigation, in the sandbox. **With no sandbox it asks before every script**, and then the script runs with your
permissions, your environment variables included: read each one.
With "Send cell values" off it still runs, but without code or samples.

**Tools** are offered as needed: the model starts with a few and loads groups when it needs them, or gets them because
of the data you opened.

**What needs your approval** when the model asks: opening a file, writing a file, saving a plot, removing a dataset
and starting a capture or CAN monitor, and running code. Text inside your data can try to steer a model; read an approval card before you allow it.

## Working with data

- **Open and export:** CSV, TSV, Parquet, JSON, NDJSON, Excel, pcap/pcapng, CAN logs (`.log`), DBC (opens as its list of messages). Export never replaces
  a file unless you say so.
- **Change:** the Data, Dataset and Find menus. A change adds a step (History tab, Undo and Redo) or, if you give a
  new name, a new dataset.
- **Filter quickly:** pick a column in the Filters panel and click a value. Click a column header to sort.
- **Search:** the box above the filters (Ctrl+F). Type words, part of a value, bytes such as `27 01`, or a pattern;
  the app works out how to match. It ignores case. An empty box clears the search.
- **Plot:** the Plot menu: line, scatter, stack, bar, pie, histogram, heatmap, box, event and network graph. Large data
  is reduced for drawing, and the panel says when it was.
- **Script:** File → Save steps as Python script writes `app.run(...)` calls. Run it with the venv's Python. Live captures cannot be
  replayed; save them to a file first.

Shortcuts: Ctrl+K commands, Ctrl+O open, Ctrl+L chat, Ctrl+Z / Ctrl+Shift+Z undo and redo, Ctrl+, settings.

## Packets and CAN

- **Capture** needs one-time setup: see [docs/capture-setup.md](docs/capture-setup.md). Do not run the app as root.
- **Long messages** split over several CAN frames are found by search, which shows their frames. Data → Reassemble
  ISO-TP makes a table of them, to read or decode as UDS. J1939's own multi-packet messages are not joined.
- **Bytes as text**: a column of bytes is shown with an ASCII view beside it (dots for unprintable bytes), unless it
  holds no readable character. Right-click its header to hide the view or add it as a real column; on hex text, to
  read it as hex. CAN data saved as hex text is read as bytes when the file is opened.
- **File → Open** takes one or several files; the format follows the extension and is asked only when that does not say.
  **File → Export** saves the active dataset as the file type you choose.
- **Query** (Data → Query, and what the chat uses) takes Polars expressions, for example
  `printable_count(pl.col('data'))`. Only listed operations exist and nothing is run as Python; code that needs more
  goes through `run_python`.
- **Chat** shows what it is doing on one line that changes as it works, and then only the answer. Approvals you
  gave or refused stay listed.
- **Copy**: select cells (drag, Shift or Ctrl+click; a row number takes the whole row), then Ctrl+C, or
  right-click → Copy with headers. It pastes into a spreadsheet as cells.
- **Filter list**: values are listed in order with their number of rows (click a header
  to sort by either); click one, Ctrl+click to add or remove values, Shift+click for a range.
  *Find a value* narrows the list. For numbers and times, type *From* / *To* and press Enter; for `time`,
  `+10` means 10 seconds after the start.
- CAN identifiers are shown in hex; the data and exported files keep them as numbers.
- **What is on the bus** (Data menu): summarise each identifier, or compare two recordings to see what changed, for
  example before and while you turn a knob.
- **DBC** (Data → Decode with DBC) turns CAN frames into named signals with their sending module. A J1939 database
  matches only the exact identifiers it lists.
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

- Investigate: while it runs, the model's notes between tool calls are not shown (the line shows the current action).
  Long results are cut rather than summarised, so a very long investigation can end on its context limit with a report.

- Stop cannot interrupt a query Polars is already running; its result is thrown away.
- Answers appear whole, not word by word.
- A file opened lazily is read again as you work: do not change it while it is open.
- A live capture or CAN monitor keeps the newest 200,000 frames.

## License

MIT, see [LICENSE](LICENSE).
