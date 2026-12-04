#!/usr/bin/env python3
"""How much of what goes wrong in a conversion do `validate` and `qc` catch, on real data?

    python3 evals/cell-positions/catch_rate.py                     # every converted dataset found
    python3 evals/cell-positions/catch_rate.py zhuang-abca-4 --json
    python3 evals/cell-positions/catch_rate.py --record            # rewrite catch_rate.json

Needs the cell-positions package (its venv) and converted outputs under
``$CELL_POSITIONS_DATA/converted`` (default ``datasets/data/converted``): run
``cell-positions convert datasets/<id>/spec.json`` first. Offline and free, but
not in CI: the data is gigabytes.

Each known-good output is validated as it is (false positives: any failed
check), then once per mutant from ``cell_positions.mutants``: a mutant counts
as caught when its named check fails. ``valid labels on the wrong cells`` is
the class the validator cannot see; it counts as caught when split-half QC
falls below its warning threshold.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

import anndata as ad

from cell_positions import __version__
from cell_positions.mutants import MUTANTS, mutate
from cell_positions.validate import SELF_RECOVERY_WARN, qc, validate

HERE = Path(__file__).resolve().parent


def run(dataset: str, data_root: Path, tmp: Path) -> dict:
    path = data_root / "converted" / f"{dataset}.h5ad"
    good = ad.read_h5ad(path)
    base = validate(path, data_root)
    fails = [c["id"] for c in base["checks"] if c["status"] == "fail"]
    base_qc, _ = qc(path, data_root)
    out = {"dataset": dataset, "n_cells": good.n_obs, "false_positives": fails,
           "baseline_self_recovery": base_qc["checks"][0].get("value"), "mutants": {}}
    for m in MUTANTS:
        bad = tmp / f"{dataset}.mutant.h5ad"
        mutate(good, m).write_h5ad(bad)
        if m.catcher == "qc.self_recovery":
            report, _ = qc(bad, data_root)
            check = report["checks"][0]
            caught = check["status"] == "warn" or (check.get("value") or 1) < SELF_RECOVERY_WARN
            out["mutants"][m.name] = {"catcher": m.catcher, "caught": caught, "value": check.get("value"),
                                      "validator_ok": validate(bad, data_root)["ok"]}
        else:
            report = validate(bad, data_root)
            status = {c["id"]: c["status"] for c in report["checks"]}
            out["mutants"][m.name] = {"catcher": m.catcher, "caught": status.get(m.catcher) == "fail",
                                      "also_failed": sorted(k for k, v in status.items() if v == "fail" and k != m.catcher)}
        bad.unlink()
    return out


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("datasets", nargs="*")
    p.add_argument("--data-root", default=os.environ.get("CELL_POSITIONS_DATA", "datasets/data"))
    p.add_argument("--json", action="store_true")
    p.add_argument("--record", action="store_true", help=f"write {HERE / 'catch_rate.json'}")
    a = p.parse_args()
    root = Path(a.data_root)
    names = a.datasets or sorted(f.stem for f in (root / "converted").glob("*.h5ad") if ".mutant" not in f.name)
    if not names:
        print(f"no converted datasets under {root / 'converted'}", file=sys.stderr)
        return 1
    with tempfile.TemporaryDirectory() as tmp:
        results = [run(n, root, Path(tmp)) for n in names]
    summary = {}
    for m in MUTANTS:
        hits = [r["mutants"][m.name]["caught"] for r in results]
        summary[m.name] = {"catcher": m.catcher, "caught": sum(hits), "of": len(hits)}
    record = {"tool_version": __version__, "datasets": results, "recall_by_class": summary,
              "false_positive_datasets": [r["dataset"] for r in results if r["false_positives"]]}
    if a.record:
        (HERE / "catch_rate.json").write_text(json.dumps(record, indent=2) + "\n")
    if a.json:
        print(json.dumps(record, indent=2))
    else:
        print(f"{'class':36} {'catcher':22} caught")
        for name, s in summary.items():
            print(f"{name:36} {s['catcher']:22} {s['caught']}/{s['of']}")
        for r in results:
            print(f"{r['dataset']}: false positives {r['false_positives'] or 'none'}; "
                  f"baseline self-recovery {r['baseline_self_recovery']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
