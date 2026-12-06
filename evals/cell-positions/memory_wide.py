#!/usr/bin/env python3
"""Peak memory of neighbour-matrix against the number of types, for `cell-positions resources`.

    packages/cell-positions/.venv/bin/python evals/cell-positions/memory_wide.py [--record]

neighbour-matrix keeps type x type arrays (20 shifted repeats among them)
and writes six type x type tables, so its memory grows with the square of the
number of types as well as with cells. This runs it on Yao with the N
smallest clusters (few cells, so the types term dominates) for several N,
subtracts the cell-count line from memory.json, and fits the remainder as
c x N². With --record, adds the rows and the fit to memory.json under "wide".
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from memory import DATA, peak

from cell_positions import scoring

DATASET = "yao2023-wmb-merfish"
NS = (1000, 2000, 3000)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--record", action="store_true")
    a = ap.parse_args()
    rec_path = Path(__file__).parent / "memory.json"
    rec = json.loads(rec_path.read_text())
    a0, b0 = (rec["fits"]["neighbour-matrix"][k] for k in ("intercept_gb", "gb_per_million_cells"))
    h5 = DATA / f"{DATASET}.h5ad"
    ds = scoring.load_dataset(h5, ROOT_DATA, "cluster")
    names, counts = np.unique(ds.types.astype(str), return_counts=True)
    order = names[np.argsort(counts, kind="stable")]
    n_cells = len(ds.types)
    rows = []
    with tempfile.TemporaryDirectory() as tmp:
        for n in NS:
            f = Path(tmp) / f"types{n}.txt"
            f.write_text("\n".join(order[:n]) + "\n")
            gb, secs, rc = peak(["neighbour-matrix", str(h5), "--level", "cluster", "--types-file", str(f),
                                 "-o", f"{tmp}/m.json"])
            extra = gb - (a0 + b0 * n_cells / 1e6)
            rows.append({"dataset": DATASET, "n_cells": n_cells, "n_types": n, "peak_gb": round(gb, 3),
                         "extra_gb": round(extra, 3), "seconds": round(secs, 1), "exit": rc})
            print(f"{n:5} types {gb:6.2f} GB (+{extra:.2f} over the cell line) {secs:6.1f} s exit {rc}", flush=True)
    ok = [r for r in rows if r["exit"] == 0]
    x = np.array([r["n_types"] ** 2 for r in ok], dtype=float)
    y = np.array([r["extra_gb"] for r in ok])
    c = float((x @ y) / (x @ x))  # least squares through the origin
    fit = {"gb_per_type_squared": c, "bytes_per_type_squared": round(c * 1e9), "n_points": len(ok)}
    print(json.dumps(fit, indent=1))
    if a.record:
        rec["wide"] = {"command": "neighbour-matrix", "rows": rows, "fit": fit}
        rec_path.write_text(json.dumps(rec, indent=1) + "\n")
    return 0


ROOT_DATA = Path(__file__).resolve().parents[2] / "datasets" / "data"

if __name__ == "__main__":
    sys.exit(main())
