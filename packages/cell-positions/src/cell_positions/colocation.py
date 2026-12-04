"""Voxel-occupancy co-location between cell types in CCF space.

For each type, count its cells in isotropic voxels (origin at the minimum
corner of the data, no parcellation input), normalise to a probability
distribution, and compare two types by the Bhattacharyya coefficient
``BC(p, q) = sum_v sqrt(p_v q_v)``: 1 when identical, 0 when disjoint.

This is the method of Brain_Cell_KG ``reports/spatial_colocation/README.md``,
moved here so the conversion QC and the scoring use one implementation. The
split-half test reproduces its validation: Yao 2023 at supertype level with
100 µm voxels recovers 82.4% of halves top-1.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from scipy import sparse


def voxelise(coords_um: np.ndarray, voxel_um: float, origin: np.ndarray | None = None) -> tuple[np.ndarray, int]:
    """Flat voxel index per cell, and the number of voxels in the grid."""
    coords_um = np.asarray(coords_um, dtype=float)
    if origin is None:
        origin = coords_um.min(axis=0)
    idx = np.floor((coords_um - origin) / voxel_um).astype(np.int64)
    shape = idx.max(axis=0) + 1
    flat = np.ravel_multi_index(idx.T, tuple(int(s) for s in shape))
    return flat, int(np.prod(shape))


def occupancy(labels: np.ndarray, voxel_idx: np.ndarray, n_voxels: int) -> tuple[np.ndarray, sparse.csr_matrix]:
    """``(types, P)``: one row per type, each row a probability distribution over voxels."""
    types, rows = np.unique(np.asarray(labels), return_inverse=True)
    m = sparse.csr_matrix((np.ones(len(rows), dtype=np.float64), (rows, voxel_idx)),
                          shape=(len(types), n_voxels))
    m.sum_duplicates()
    sums = np.asarray(m.sum(axis=1)).ravel()
    return types, sparse.diags(1.0 / sums) @ m


def bhattacharyya(p: sparse.csr_matrix) -> np.ndarray:
    """Pairwise BC between the rows of ``p`` (dense, types x types)."""
    q = p.copy()
    q.data = np.sqrt(q.data)
    return (q @ q.T).toarray()


def split_half(coords_um: np.ndarray, labels: np.ndarray, voxel_um: float = 100.0,
               min_cells: int = 200, seed: int = 0,
               origin: np.ndarray | None = None) -> tuple[pd.DataFrame, dict]:
    """Split each type with ≥ ``min_cells`` cells into random halves A and B, and ask
    whether each half's nearest neighbour by BC is its own other half.

    Types under ``min_cells`` are left out entirely, as in the reference run.
    ``origin`` anchors the grid (default: the data's minimum corner, as in the
    reference run; the scoring passes the CCF origin so datasets share a grid).
    Returns one row per half, and a summary.
    """
    labels = np.asarray(labels).astype(str)
    coords_um = np.asarray(coords_um, dtype=float)
    ok = np.all(np.isfinite(coords_um), axis=1)
    coords_um, labels = coords_um[ok], labels[ok]
    counts = pd.Series(labels).value_counts()
    keep_types = counts[counts >= min_cells].index.to_numpy()
    if len(keep_types) < 2:
        return pd.DataFrame(), {"n_types": len(keep_types), "top1_recovery": None,
                                "both_halves_top1": None}
    # Integer codes: string isin and == over millions of cells dominated the runtime.
    # Same types, same sorted order, same draws: the results are unchanged.
    names_all, codes = np.unique(labels, return_inverse=True)
    keep_codes = np.flatnonzero(np.isin(names_all, keep_types))
    keep = np.isin(codes, keep_codes)
    coords_um, labels, codes = coords_um[keep], labels[keep], codes[keep]

    rng = np.random.default_rng(seed)
    half = np.empty(len(labels), dtype="<U1")
    order = np.argsort(codes, kind="stable")
    bounds = np.searchsorted(codes[order], keep_codes)
    ends = np.r_[bounds[1:], len(order)]
    for start, end in zip(bounds, ends, strict=True):
        idx = np.sort(order[start:end])
        rng.shuffle(idx)
        mid = len(idx) // 2
        half[idx[:mid]] = "A"
        half[idx[mid:]] = "B"
    pseudo = np.char.add(np.char.add(labels, "__"), half)

    vidx, n_vox = voxelise(coords_um, voxel_um, origin)
    names, p = occupancy(pseudo, vidx, n_vox)
    bc = bhattacharyya(p)
    np.fill_diagonal(bc, -np.inf)
    pos = {n: i for i, n in enumerate(names)}
    n_cells = np.bincount(np.searchsorted(names, pseudo), minlength=len(names))

    rows = []
    for i, name in enumerate(names):
        base, h = name.rsplit("__", 1)
        j = pos[f"{base}__{'B' if h == 'A' else 'A'}"]
        order = np.argsort(-bc[i], kind="stable")
        rank = int(np.flatnonzero(order == j)[0]) + 1
        rows.append({"label": base, "half": h, "n_cells": int(n_cells[i]),
                     "self_bc": float(bc[i, j]), "self_rank": rank,
                     "best_other_bc": float(bc[i, order[0]]),
                     "best_other_label": str(names[order[0]])})
    out = pd.DataFrame(rows).sort_values(["label", "half"]).reset_index(drop=True)
    top1 = out["self_rank"] == 1
    both = top1.groupby(out["label"]).all()
    summary = {
        "n_types": len(keep_types),
        "n_cells": len(labels),
        "top1_recovery": round(float(top1.mean()), 4),
        "both_halves_top1": round(float(both.mean()), 4),
        "median_self_rank": float(out["self_rank"].median()),
    }
    return out, summary
