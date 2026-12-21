#!/usr/bin/env python3
"""Peak memory of each scoring command against dataset size, for `cell-positions resources`.

    packages/cell-positions/.venv/bin/python evals/cell-positions/memory.py [--record] [--command C ...]

Runs each command once per converted dataset under /usr/bin/time (macOS -l
or GNU -v), reads the peak resident set size, and fits peak = a + b x cells
(millions) per command by least squares. With --record, writes
memory.json beside this script; the coefficients in
cell_positions/resources.py come from it, rounded up. With --command, only
those commands run, and --record replaces their rows in memory.json and keeps
the rest. Needs the converted data (datasets/README.md); not in CI.
"""

from __future__ import annotations

import argparse
import json
import platform
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import h5py
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
CLI = str(Path(sys.executable).parent / "cell-positions")
DATA = ROOT / "datasets" / "data" / "converted"
DATASETS = ("zhuang-abca-4", "zhuang-abca-2", "zhuang-abca-1", "yao2023-wmb-merfish")
TYPE = "CS20230722_SUPT_0435"


def n_cells(path: Path) -> int:
    with h5py.File(path, "r") as f:
        obs = f["obs"]
        return int(obs[obs.attrs.get("_index", "_index")].shape[0])


def peak(args: list[str]) -> tuple[float, float, int]:
    """(peak GB, seconds, exit code) of one command."""
    flag = "-l" if platform.system() == "Darwin" else "-v"
    t0 = time.time()
    p = subprocess.run(["/usr/bin/time", flag, CLI, *args], capture_output=True, text=True, cwd=ROOT)
    secs = time.time() - t0
    if flag == "-l":
        m = re.search(r"(\d+)\s+maximum resident set size", p.stderr)
        gb = int(m.group(1)) / 1e9
    else:
        m = re.search(r"Maximum resident set size \(kbytes\): (\d+)", p.stderr)
        gb = int(m.group(1)) * 1024 / 1e9
    return gb, secs, p.returncode


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--record", action="store_true")
    ap.add_argument("--command", nargs="+", help="only these commands; --record then merges into memory.json")
    a = ap.parse_args()
    rows = []
    with tempfile.TemporaryDirectory() as tmp:
        for d in DATASETS:
            h5 = DATA / f"{d}.h5ad"
            if not h5.exists():
                continue
            n = n_cells(h5)
            cal = f"{tmp}/{d}.cal.json"
            commands = {
                "calibrate": ["calibrate", str(h5), "--level", "supertype", "-o", cal],
                "score": ["score", str(h5), "--calibration", cal, "--pair", TYPE, "CS20230722_SUPT_0433",
                          "--layer", "1", "2", "-o", f"{tmp}/s.json"],
                "region-profile": ["region-profile", str(h5), "--level", "supertype", "--type", TYPE,
                                   "--region", "RT", "-o", f"{tmp}/r.json"],
                "census": ["census", str(h5), "--level", "cluster", "--region", "TH", "-o", f"{tmp}/c.json"],
                "neighbour-matrix": ["neighbour-matrix", str(h5), "--level", "cluster", "--region", "TH",
                                     "-o", f"{tmp}/m.json"],
                "controls": ["controls", str(h5), "--calibration", cal, "--layer2", "-o", f"{tmp}/k.json"],
                # Every thalamic cluster: memory must not grow with the number of types.
                "domains": ["domains", str(h5), "--level", "cluster", "--all-types", "--region", "TH",
                            "--mirror", "atlas", "--n-null", "0", "-o", f"{tmp}/d.json"],
            }
            if a.command:
                commands = {k: v for k, v in commands.items() if k in a.command}
            for cmd, args in commands.items():
                gb, secs, rc = peak(args)
                rows.append({"dataset": d, "n_cells": n, "command": cmd, "peak_gb": round(gb, 3),
                             "seconds": round(secs, 1), "exit": rc})
                print(f"{d:22} {n:>9,} {cmd:17} {gb:5.2f} GB {secs:6.1f} s exit {rc}", flush=True)
    path = Path(__file__).parent / "memory.json"
    old = json.loads(path.read_text()) if a.command and path.exists() else {}
    if old:
        rows = [r for r in old["rows"] if r["command"] not in a.command] + rows
    fits = {}
    for cmd in sorted({r["command"] for r in rows}):
        pts = [(r["n_cells"] / 1e6, r["peak_gb"]) for r in rows if r["command"] == cmd and r["exit"] == 0]
        if len(pts) >= 2:
            x, y = np.array(pts).T
            b, a0 = np.polyfit(x, y, 1)
            resid = float(np.max(np.abs(y - (a0 + b * x))))
            fits[cmd] = {"intercept_gb": round(float(a0), 3), "gb_per_million_cells": round(float(b), 3),
                         "max_residual_gb": round(resid, 3), "n_points": len(pts)}
    print(json.dumps(fits, indent=1))
    if a.record:
        out = {**old, "machine": f"{platform.system()} {platform.machine()}", "python": platform.python_version(),
               "rows": rows, "fits": fits}
        path.write_text(json.dumps(out, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
