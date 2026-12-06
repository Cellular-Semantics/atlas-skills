"""Will a command fit in this machine's memory? An estimate from the dataset's cell count.

Peak memory of each scoring command grows linearly with the number of cells
(the converted h5ad holds positions and labels, no expression matrix).
``FITS`` are least-squares lines through measurements on four datasets of
0.16M to 3.7M cells (``evals/cell-positions/memory.py``, recorded in
``memory.json``), with intercept and slope rounded up so that the line
covers every measurement; ``HEADROOM`` covers run-to-run variation (calibrate
on Yao peaked at 4.3 GB in one run and 4.8 GB in the next). The estimate is
for one command at a time: two run side by side need the sum.
"""

from __future__ import annotations

import os
import platform
import re
import subprocess
from pathlib import Path

import h5py

#: command -> (GB, GB per million cells)
FITS = {
    "calibrate": (0.25, 1.25),
    "score": (0.2, 1.05),
    "region-profile": (0.8, 0.7),
    "census": (0.25, 0.65),
    "neighbour-matrix": (0.3, 0.65),
    "controls": (0.8, 1.0),
}
HEADROOM = 1.25


def n_cells(h5ad: Path) -> int:
    """Cells in a converted h5ad, read from the obs index without loading the file."""
    with h5py.File(h5ad, "r") as f:
        obs = f["obs"]
        return int(obs[obs.attrs.get("_index", "_index")].shape[0])


def estimate_gb(command: str, cells: int) -> float:
    a, b = FITS[command]
    return round(HEADROOM * (a + b * cells / 1e6), 2)


def total_gb() -> float | None:
    try:
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 1e9
    except (ValueError, OSError, AttributeError):
        return None


def parse_vm_stat(text: str) -> float | None:
    """GB that macOS can hand to a new process: free, inactive and speculative pages."""
    m = re.search(r"page size of (\d+) bytes", text)
    if not m:
        return None
    page = int(m.group(1))
    pages = 0
    for key in ("Pages free", "Pages inactive", "Pages speculative"):
        k = re.search(rf"{key}:\s+(\d+)", text)
        if k:
            pages += int(k.group(1))
    return pages * page / 1e9


def parse_meminfo(text: str) -> float | None:
    m = re.search(r"MemAvailable:\s+(\d+) kB", text)
    return int(m.group(1)) * 1024 / 1e9 if m else None


def available_gb() -> float | None:
    """Memory available without swapping, where the OS says; None where it cannot be read."""
    try:
        if platform.system() == "Linux":
            return parse_meminfo(Path("/proc/meminfo").read_text())
        if platform.system() == "Darwin":
            return parse_vm_stat(subprocess.run(["vm_stat"], capture_output=True, text=True, timeout=10).stdout)
    except (OSError, subprocess.SubprocessError):
        return None
    return None


def check(h5ad: Path, commands: list[str] | None = None) -> dict:
    cells = n_cells(h5ad)
    total, avail = total_gb(), available_gb()
    rows = []
    for cmd in commands or list(FITS):
        need = estimate_gb(cmd, cells)
        if total is not None and need > total:
            status = "too_large"
        elif avail is not None and need > avail:
            status = "tight"
        else:
            status = "ok"
        rows.append({"command": cmd, "estimate_gb": need, "status": status})
    worst = "too_large" if any(r["status"] == "too_large" for r in rows) else (
        "tight" if any(r["status"] == "tight" for r in rows) else "ok")
    return {"kind": "cell-positions resources", "h5ad": str(h5ad), "n_cells": cells,
            "total_gb": None if total is None else round(total, 1),
            "available_gb": None if avail is None else round(avail, 1),
            "headroom": HEADROOM, "commands": rows, "status": worst}
