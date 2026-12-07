#!/usr/bin/env python3
"""Re-capture the pinned file listings. Dev-only, network, about a minute.

    python scripts/snapshot_listings.py                     # dataset-retrieval on PATH
    python scripts/snapshot_listings.py --cmd "uvx --from packages/dataset-retrieval dataset-retrieval"

For every case in ``src/dataset_retrieval_eval/data/retrieval/cases.jsonl`` it
runs ``dataset-retrieval list-files <accession>`` and stores the CLI's JSON,
unchanged, as ``listings/<case.listing>``. It then rewrites the ``snapshot_date``,
the CLI version and the ``listings`` index in ``SOURCE.json`` (every other key
is kept), and reports every gold file name (required, forbidden) that is no
longer in its listing.

Deposits change (a file is renamed, a tar is replaced), so the truth is dated.
Re-capturing is a new snapshot, hence a new baseline: the cases are not edited
here. A gold name that has vanished is printed and the exit status is 1; fix the
case by hand.

GEO answers 503 under load, so listings are taken one at a time, with retries.
"""
from __future__ import annotations

import argparse
import json
import shlex
import subprocess
import sys
import time
from datetime import date
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "src" / "dataset_retrieval_eval" / "data" / "retrieval"


def run(cmd: list[str], accession: str, tries: int = 5) -> dict:
    last = ""
    for n in range(tries):
        out = subprocess.run([*cmd, "list-files", accession], capture_output=True, text=True)
        try:
            body = json.loads(out.stdout)
        except json.JSONDecodeError:
            body = None
        if out.returncode == 0 and body and "blocker" not in body:
            return body
        last = (body or {}).get("message") or out.stderr[:200]
        time.sleep(4 * (n + 1))
    raise SystemExit(f"list-files {accession} failed: {last}")


def gold_names(case: dict) -> set[str]:
    names = set(case.get("forbidden") or []) | set(case.get("forbidden_as_counts") or [])
    for alt in case.get("required") or []:
        names |= set(alt)
    names |= set((case.get("required_any") or {}).get("from") or [])
    return names


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--cmd", default="dataset-retrieval", help="how to run the CLI")
    args = ap.parse_args()
    cmd = shlex.split(args.cmd)

    version = subprocess.run([*cmd, "--version"], capture_output=True, text=True).stdout.strip()
    cases = [json.loads(line) for line in (DATA / "cases.jsonl").read_text().splitlines() if line.strip()]
    index, missing = {}, []
    for case in cases:
        body = run(cmd, case["accession"])
        (DATA / "listings" / case["listing"]).write_text(json.dumps(body, indent=2) + "\n")
        names = {f["name"] for f in body["files"]}
        index[case["listing"]] = {"accession": case["accession"], "portal": body["portal"],
                                  "n_files": len(names)}
        missing += [f"{case['id']}: {n}" for n in sorted(gold_names(case) - names)]
        print(f"{case['accession']}: {len(names)} files")
        time.sleep(1)

    source_path = DATA / "SOURCE.json"
    source = json.loads(source_path.read_text())
    source.update(snapshot_date=date.today().isoformat(), cli=version, n_cases=len(cases),
                  listings=index)
    source_path.write_text(json.dumps(source, indent=2, ensure_ascii=False) + "\n")
    for line in missing:
        print(f"GOLD NAME NOT IN LISTING {line}", file=sys.stderr)
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
