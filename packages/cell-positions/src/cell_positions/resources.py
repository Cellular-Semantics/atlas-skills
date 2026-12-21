"""Will a command fit in the memory this process may use? An estimate from the dataset's size.

Peak memory of each scoring command grows linearly with the number of cells
(the converted h5ad holds positions and labels, no expression matrix).
``FITS`` are least-squares lines through measurements on four datasets of
0.16M to 3.7M cells (``evals/cell-positions/memory.py``, recorded in
``memory.json``), with intercept and slope rounded up so that the line
covers every measurement; ``HEADROOM`` covers run-to-run variation (calibrate
on Yao peaked at 4.3 GB in one run and 4.8 GB in the next).

neighbour-matrix also keeps type x type arrays and writes type x type tables,
so it adds a term in the square of the number of types
(``evals/cell-positions/memory_wide.py``). The other commands' memory does
not grow appreciably with the number of types or pairs: region-profile holds
one region's distances at a time, and score and controls keep a few numbers
per pair.

The memory this process may use is the smallest of: the machine's physical
memory, a cgroup limit on this process (containers, and batch schedulers that
enforce limits with cgroups), a Slurm job's memory, and a limit the caller
gives (``limit_gb``: e.g. an LSF job's -M, which a process cannot see when
LSF polls rather than using cgroups). Estimates are for one command at a
time: commands run side by side need the sum.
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
    # Measured with every thalamic cluster at once (--all-types --region TH): masks are
    # built one type at a time, so the section images and the census set the peak.
    "domains": (0.55, 0.75),
}
#: neighbour-matrix: GB per (number of types)², from memory_wide.py on Yao (3,000
#: types: 5.7 GB over the cell line, 630 bytes per type²), rounded up.
NEIGHBOUR_MATRIX_GB_PER_TYPE2 = 7.0e-7
HEADROOM = 1.25
#: cgroup limits at or above this mean "no limit" (cgroup v1 writes a page-rounded 2^63).
_UNLIMITED = 2 ** 60


def n_cells(h5ad: Path) -> int:
    """Cells in a converted h5ad, read from the obs index without loading the file."""
    with h5py.File(h5ad, "r") as f:
        obs = f["obs"]
        return int(obs[obs.attrs.get("_index", "_index")].shape[0])


def estimate_gb(command: str, cells: int, n_types: int | None = None) -> float:
    a, b = FITS[command]
    gb = a + b * cells / 1e6
    if command == "neighbour-matrix" and n_types:
        gb += NEIGHBOUR_MATRIX_GB_PER_TYPE2 * n_types ** 2
    return round(HEADROOM * gb, 2)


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
    """Memory the machine can give without swapping, where the OS says; None where it cannot be read."""
    try:
        if platform.system() == "Linux":
            return parse_meminfo(Path("/proc/meminfo").read_text())
        if platform.system() == "Darwin":
            return parse_vm_stat(subprocess.run(["vm_stat"], capture_output=True, text=True, timeout=10).stdout)
    except (OSError, subprocess.SubprocessError):
        return None
    return None


def _read(path: Path) -> str | None:
    try:
        return path.read_text().strip()
    except OSError:
        return None


def cgroup_memory(proc_cgroup: str, root: Path = Path("/sys/fs/cgroup"), read=_read) -> tuple[float, float | None] | None:
    """(limit GB, used GB or None) of the tightest memory limit on this process's
    cgroup or its ancestors; None when there is none. ``proc_cgroup`` is the text
    of /proc/self/cgroup; ``read`` reads a file (or returns None), for tests."""
    best = None
    for line in proc_cgroup.splitlines():
        parts = line.split(":", 2)
        if len(parts) != 3:
            continue
        hier, controllers, path = parts
        if hier == "0" and controllers == "":          # cgroup v2
            base, limit_f, used_f = root, "memory.max", "memory.current"
        elif "memory" in controllers.split(","):         # cgroup v1
            base, limit_f, used_f = root / "memory", "memory.limit_in_bytes", "memory.usage_in_bytes"
        else:
            continue
        rel = Path(path.lstrip("/"))
        for d in [rel, *rel.parents]:
            raw = read(base / d / limit_f)
            if raw is None or raw == "max" or not raw.isdigit() or int(raw) >= _UNLIMITED:
                continue
            used = read(base / d / used_f)
            cand = (int(raw) / 1e9, int(used) / 1e9 if used and used.isdigit() else None)
            if best is None or cand[0] < best[0]:
                best = cand
    return best


def slurm_memory_gb(env: dict) -> float | None:
    """A Slurm job's memory from its environment (MB), per node or per CPU times CPUs."""
    if env.get("SLURM_MEM_PER_NODE", "").isdigit():
        return int(env["SLURM_MEM_PER_NODE"]) * 1024 ** 2 / 1e9
    per_cpu, cpus = env.get("SLURM_MEM_PER_CPU", ""), env.get("SLURM_CPUS_ON_NODE", "")
    if per_cpu.isdigit() and cpus.isdigit():
        return int(per_cpu) * int(cpus) * 1024 ** 2 / 1e9
    return None


def limits(limit_gb: float | None = None) -> dict:
    """The memory this process may use: limit, its source, and what is available now."""
    host_total, host_avail = total_gb(), available_gb()
    cands = []
    if host_total is not None:
        cands.append((host_total, "host", None))
    cg = cgroup_memory(_read(Path("/proc/self/cgroup")) or "") if platform.system() == "Linux" else None
    if cg:
        cands.append((cg[0], "cgroup", None if cg[1] is None else cg[0] - cg[1]))
    slurm = slurm_memory_gb(dict(os.environ))
    if slurm:
        cands.append((slurm, "slurm", None))
    if limit_gb:
        cands.append((limit_gb, "given", None))
    if not cands:
        return {"total_gb": None, "limit_gb": None, "limit_source": None, "available_gb": host_avail}
    limit, source, room = min(cands, key=lambda c: c[0])
    avail = [v for v in (host_avail, room, limit if source != "host" else None) if v is not None]
    return {"total_gb": host_total, "limit_gb": limit, "limit_source": source,
            "available_gb": min(avail) if avail else None}


def check(h5ad: Path, commands: list[str] | None = None, n_types: int | None = None,
          limit_gb: float | None = None) -> dict:
    cells = n_cells(h5ad)
    lim = limits(limit_gb)
    rows = []
    for cmd in commands or list(FITS):
        need = estimate_gb(cmd, cells, n_types)
        if lim["limit_gb"] is not None and need > lim["limit_gb"]:
            status = "too_large"
        elif lim["available_gb"] is not None and need > lim["available_gb"]:
            status = "tight"
        else:
            status = "ok"
        rows.append({"command": cmd, "estimate_gb": need, "status": status})
    worst = "too_large" if any(r["status"] == "too_large" for r in rows) else (
        "tight" if any(r["status"] == "tight" for r in rows) else "ok")
    r1 = lambda v: None if v is None else round(v, 1)  # noqa: E731
    return {"kind": "cell-positions resources", "h5ad": str(h5ad), "n_cells": cells, "n_types": n_types,
            "total_gb": r1(lim["total_gb"]), "limit_gb": r1(lim["limit_gb"]), "limit_source": lim["limit_source"],
            "available_gb": r1(lim["available_gb"]), "headroom": HEADROOM, "commands": rows, "status": worst}
