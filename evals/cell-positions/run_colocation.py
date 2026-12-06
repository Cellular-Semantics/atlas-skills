#!/usr/bin/env python3
"""Calibrate, run the controls and profile every type against its main region, per dataset.

    packages/cell-positions/.venv/bin/python evals/cell-positions/run_colocation.py yao2023-wmb-merfish zhuang-abca-1

Writes to datasets/<id>/colocation/: the calibration, the controls report
(with Layer 2 for the controls that expect it), and the region profiles of
every supertype with enough CCF cells (without the per-bin density, to keep
the committed file small). Then compares the first two datasets' controls at
category level. Needs the converted data (datasets/README.md); not in CI.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

CLI = str(Path(sys.executable).parent / "cell-positions")
ROOT = Path(__file__).resolve().parents[2]


def run(args: list[str]) -> dict:
    t0 = time.time()
    p = subprocess.run([CLI, *args], capture_output=True, text=True, cwd=ROOT)
    try:
        out = json.loads(p.stdout)
    except ValueError:
        sys.exit(f"{' '.join(args[:2])} failed (exit {p.returncode}):\n{p.stderr[-2000:]}")
    print(f"  {args[0]}: exit {p.returncode}, {time.time() - t0:.0f} s", flush=True)
    if p.returncode not in (0,):
        sys.exit(json.dumps(out, indent=1))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("datasets", nargs="+")
    ap.add_argument("--level", default="supertype")
    a = ap.parse_args()
    reports = []
    for d in a.datasets:
        print(d, flush=True)
        out = ROOT / "datasets" / d / "colocation"
        out.mkdir(parents=True, exist_ok=True)
        h5ad = f"datasets/data/converted/{d}.h5ad"
        cal = out / f"calibration.{a.level}.json"
        run(["calibrate", h5ad, "--level", a.level, "-o", str(cal)])
        run(["controls", h5ad, "--calibration", str(cal), "--layer2", "-o", str(out / f"controls.{a.level}.json")])
        run(["region-profile", h5ad, "--level", a.level, "--calibration", str(cal), "--all-types", "--no-density",
             "-o", str(out / f"region_profiles.{a.level}.json")])
        reports.append(out / f"controls.{a.level}.json")
    if len(reports) >= 2:
        cmp = run(["compare-controls", str(reports[0]), str(reports[1])])
        (ROOT / "datasets" / a.datasets[0] / "colocation" / f"controls_vs_{a.datasets[1]}.{a.level}.json").write_text(
            json.dumps(cmp, indent=1, ensure_ascii=False) + "\n")
        print(json.dumps(cmp, indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
