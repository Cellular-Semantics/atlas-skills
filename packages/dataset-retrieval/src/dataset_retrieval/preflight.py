"""Will this dataset fit? Memory and disk estimate from file metadata, without loading it.

Ported from evidencell's annotation_transfer.preflight. It reports; it never prompts or
exits. Whether to go ahead on a tight machine is the caller's decision.
"""

from __future__ import annotations

import gzip
import shutil
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import h5py
import psutil

from .common import EXIT_BAD_INPUT, Blocker

# Sparse CSR: ~12 bytes per nonzero (8 data + 4 index). Typical scRNA-seq has 90-95%
# zeros, so 10% fill is a conservative estimate, with headroom for load overhead.
_SPARSE_FILL_FRACTION = 0.10
_BYTES_PER_NNZ = 12
_SAFETY_FACTOR = 1.5
_GIB = 1024**3


@dataclass
class PreflightReport:
    path: str
    method: str
    n_cells: int | None
    n_genes: int | None
    est_memory_gb: float
    available_memory_gb: float
    fits_memory: bool
    free_disk_gb: float
    file_size_gb: float | None
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def estimate_sparse_memory_gb(n_cells: int, n_genes: int) -> float:
    nnz_est = n_cells * n_genes * _SPARSE_FILL_FRACTION
    return (nnz_est * _BYTES_PER_NNZ * _SAFETY_FACTOR) / _GIB


def available_memory_gb() -> float:
    return psutil.virtual_memory().available / _GIB


def free_disk_gb(workdir: Path | str) -> float:
    return shutil.disk_usage(workdir).free / _GIB


def _count_lines(path: Path) -> int:
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt") as fh:  # type: ignore[operator]
        return sum(1 for _ in fh)


def _shape_of(x: h5py.Group | h5py.Dataset) -> tuple[int, int]:
    if "shape" in x.attrs:
        s = tuple(int(v) for v in x.attrs["shape"])
    elif isinstance(x, h5py.Dataset):
        s = tuple(int(v) for v in x.shape)
    else:
        s = (0, 0)
    return (s[0], s[1]) if len(s) >= 2 else (0, 0)


def h5ad_shape(path: Path) -> tuple[int, int] | None:
    """(n_cells, n_genes) from X or raw/X attrs, or None if neither is there."""
    with h5py.File(path, "r") as f:
        if "X" in f:
            return _shape_of(f["X"])
        if "raw" in f and "X" in f["raw"]:
            return _shape_of(f["raw"]["X"])
        # no matrix: fall back to the obs/var index lengths
        return None


def tenx_h5_shape(path: Path) -> tuple[int, int] | None:
    """(n_cells, n_genes) of a CellRanger .h5; the stored shape is genes x cells."""
    with h5py.File(path, "r") as f:
        grp = f.get("matrix")
        if grp is None:
            for k in f.keys():
                if isinstance(f[k], h5py.Group) and "barcodes" in f[k]:
                    grp = f[k]
                    break
        if grp is None or "shape" not in grp:
            return None
        g, c = (int(v) for v in grp["shape"][:2])
        return c, g


def mtx_bundle_shape(mtx_dir: Path) -> tuple[int, int]:
    n_cells = n_genes = 0
    for name in ("barcodes.tsv", "barcodes.tsv.gz"):
        if (mtx_dir / name).exists():
            n_cells = _count_lines(mtx_dir / name)
            break
    for name in ("features.tsv", "features.tsv.gz", "genes.tsv", "genes.tsv.gz"):
        if (mtx_dir / name).exists():
            n_genes = _count_lines(mtx_dir / name)
            break
    return n_cells, n_genes


def _heuristic_factor(path: Path) -> float:
    suffix = path.suffix.lower()
    if suffix in (".rds", ".robj"):
        return 10.0
    if suffix == ".loom":
        return 3.0
    return 5.0


def check_resources(path: Path | str, workdir: Path | str | None = None) -> PreflightReport:
    """Auto-detect the format and estimate memory; also report free disk in `workdir`."""
    p = Path(path)
    if not p.exists():
        raise Blocker("unreadable_input", f"{p} does not exist", EXIT_BAD_INPUT, path=str(p))
    workdir = Path(workdir) if workdir else Path.cwd()
    notes: list[str] = []
    n_cells: int | None = None
    n_genes: int | None = None
    method = "file_size_heuristic"
    if p.is_dir():
        size_bytes = sum(f.stat().st_size for f in p.iterdir() if f.is_file())
    else:
        size_bytes = p.stat().st_size
    file_size_gb = size_bytes / _GIB

    try:
        if p.is_dir():
            if not list(p.glob("matrix.mtx*")):
                raise Blocker(
                    "unreadable_input",
                    f"{p} is a directory without matrix.mtx[.gz]",
                    EXIT_BAD_INPUT,
                    path=str(p),
                )
            n_cells, n_genes = mtx_bundle_shape(p)
            method = "mtx_line_count"
        elif p.suffix == ".h5ad":
            shape = h5ad_shape(p)
            if shape is None:
                notes.append("h5ad has no X or raw/X; falling back to the file-size estimate")
            else:
                n_cells, n_genes = shape
                method = "h5ad_shape"
        elif p.suffix == ".h5":
            shape = tenx_h5_shape(p)
            if shape is None:
                notes.append("HDF5 file is not a 10x matrix; using the file-size estimate")
            else:
                n_cells, n_genes = shape
                method = "10x_h5_shape"
    except OSError as exc:
        raise Blocker(
            "unreadable_input", f"cannot read {p}: {exc}", EXIT_BAD_INPUT, path=str(p)
        ) from exc

    if n_cells is not None and n_genes is not None:
        est = estimate_sparse_memory_gb(n_cells, n_genes)
    else:
        est = file_size_gb * _heuristic_factor(p)
        notes.append(
            f"no dimensions available; estimated as {_heuristic_factor(p):g}x the file size"
        )
    avail = available_memory_gb()
    disk = free_disk_gb(workdir)
    fits = est < avail
    if not fits:
        notes.append("estimated memory exceeds available RAM; loading may swap or be killed")
    if disk < file_size_gb * 3:
        notes.append("free disk in the workdir is under 3x the input size")
    return PreflightReport(
        path=str(p),
        method=method,
        n_cells=n_cells,
        n_genes=n_genes,
        est_memory_gb=est,
        available_memory_gb=avail,
        fits_memory=fits,
        free_disk_gb=disk,
        file_size_gb=file_size_gb,
        notes=notes,
    )
