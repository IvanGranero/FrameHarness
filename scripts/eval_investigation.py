"""Run the investigation cases (tests/investigation_cases.py) against one or more models and write a report.

    venv/bin/python scripts/eval_investigation.py --list
    FRAMEHARNESS_API_KEY=... venv/bin/python scripts/eval_investigation.py --model Provider/model --confirm-cost

Every run calls the model and COSTS MONEY (at most --max-usd per run), so nothing is sent without --confirm-cost.
The key is read from FRAMEHARNESS_API_KEY only; the script reads no .env file and not the system keyring.
Code in the runs is approved only when it runs in the sandbox; this script never runs code without one.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))

from pyharness import load_catalog  # noqa: E402

from frameharness.core.agent import build_client  # noqa: E402
from frameharness.core.investigate import Limits, detect_sandbox  # noqa: E402
from investigation_cases import CASES, result_record, run_case, summary_markdown  # noqa: E402


def catalog_path(given: str | None) -> Path | None:
    candidates = [given, os.environ.get("FRAMEHARNESS_MODELS"), "models.json",
                  Path.home() / ".config" / "frameharness" / "models.json"]
    return next((Path(c) for c in candidates if c and Path(c).is_file()), None)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--list", action="store_true", help="list the cases and exit")
    parser.add_argument("--model", action="append", default=[], help="catalog reference, e.g. Provider/model (repeatable)")
    parser.add_argument("--case", action="append", default=[], help="a case name (repeatable); default all")
    parser.add_argument("--runs", type=int, default=1, help="runs per case and model; each uses its own data seed")
    parser.add_argument("--catalog", help="models file (default: FRAMEHARNESS_MODELS, ./models.json, ~/.config/frameharness)")
    parser.add_argument("--out", default="eval_results", help="folder for the results")
    parser.add_argument("--max-calls", type=int, default=Limits().max_tool_calls)
    parser.add_argument("--minutes", type=float, default=Limits().minutes)
    parser.add_argument("--max-usd", type=float, default=1.0, help="per run; 0 for no limit")
    parser.add_argument("--confirm-cost", action="store_true", help="allow calls that cost money")
    parser.add_argument("--allow-no-sandbox", action="store_true",
                        help="run although there is no sandbox: every script is then refused, and the runs measure a model without code")
    args = parser.parse_args(argv)

    if args.list:
        for case in CASES.values():
            print(f"{case.name}: {case.question}")
        return 0
    unknown = [name for name in args.case if name not in CASES]
    if unknown or not args.model:
        print(f"Unknown case(s) {unknown}; cases: {', '.join(CASES)}" if unknown else "Give at least one --model.")
        return 2
    names = args.case or list(CASES)
    worst = args.runs * len(names) * len(args.model) * args.max_usd
    if not args.confirm_cost:
        print(f"{args.runs * len(names) * len(args.model)} run(s) would call a paid model"
              + (f", at most ${worst:.2f} in total" if args.max_usd else ", with no spending limit")
              + ". Nothing was sent. Add --confirm-cost to go ahead.")
        return 2
    sandbox, why = detect_sandbox()
    print(f"Sandbox: {'available' if sandbox else 'NOT available (' + why + ')'}")
    if not sandbox and not args.allow_no_sandbox:
        print("Without a sandbox every script would be refused and the results would not show what the model can do. "
              "Nothing was sent. Fix that, or add --allow-no-sandbox.")
        return 2
    key = os.environ.get("FRAMEHARNESS_API_KEY")
    path = catalog_path(args.catalog)
    if not key or path is None:
        print("Needs FRAMEHARNESS_API_KEY in the environment and a models file.")
        return 2
    catalog = load_catalog(path)
    missing = [m for m in args.model if m not in catalog]
    if missing:
        print(f"Not in {path}: {', '.join(missing)}. Models: {', '.join(catalog)}")
        return 2

    out = Path(args.out) / time.strftime("%Y%m%d-%H%M%S")
    out.mkdir(parents=True)
    records = []
    for reference in args.model:
        for name in names:
            for run in range(args.runs):
                client, pricing = build_client(path, reference, key)
                priced = pricing if (pricing.input or pricing.output) else None
                limits = Limits(max_tool_calls=args.max_calls, minutes=args.minutes, max_usd=args.max_usd or None)
                with tempfile.TemporaryDirectory(prefix="frameharness-eval-") as folder:
                    outcome = run_case(CASES[name], client, Path(folder), seed=run, limits=limits, pricing=priced,
                                       context_window=catalog[reference].capabilities.context_window,
                                       progress=lambda line: print(f"    {line}", flush=True))
                record = result_record(reference, CASES[name], run, outcome)
                records.append(record)
                print(f"{reference} {name} #{run}: {'PASS' if record['passed'] else 'FAIL'} "
                      f"({record['calls']} calls, {record['seconds']}s, ${record['usd']})", flush=True)
                (out / f"{reference.replace('/', '_')}-{name}-{run}.json").write_text(json.dumps(record, indent=2))
    (out / "summary.md").write_text(summary_markdown(records))
    print(f"\n{summary_markdown(records)}\nWritten to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
