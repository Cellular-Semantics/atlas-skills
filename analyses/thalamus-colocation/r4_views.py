"""Section views for report 4's examples: the type's cells, all cells, the type's domain edge, CCF boundaries.

    packages/cell-positions/.venv/bin/python analyses/thalamus-colocation/r4_views.py

For each example in r4_discrete.EXAMPLES, the section holding most of its
cells, in that section's own coordinates: the domain's edge pixels (the same
surface and threshold as r4_discrete.py), the type's cells, a sample of all
cells within the window, and the CCF structure boundaries as the cells'
registered labels place them. The maps are in section coordinates, so the
atlas volume cannot be drawn on them directly; instead each CCF_GRID_UM pixel
near a cell takes the commonest structure among its CCF_K nearest cells, and
a boundary is drawn where neighbouring pixels differ. That is where the
registration put each boundary relative to the cells shown. Writes
results/r4_views.json.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
from scipy import ndimage
from scipy.spatial import cKDTree
from scipy.stats import mode

sys.path.insert(0, str(Path(__file__).parent))
from common import load, profile, write
from r4_discrete import (
    DATASET,
    DOMAIN_FRAC,
    EXAMPLES,
    GRID_UM,
    MIN_SECTION_CELLS,
    Section,
    patch_min,
)

from cell_positions import scoring

MAX_BG = 12000
PAD_UM = 600.0
CCF_GRID_UM = 20.0
CCF_K = 15
#: Pixels further than this from any cell are outside the tissue and get no label.
CCF_REACH_UM = 40.0
#: Label a structure where it holds at least this many pixels in the window.
CCF_LABEL_MIN_PX = 40


def parcel_grid(xy: np.ndarray, names: np.ndarray, lo: np.ndarray, hi: np.ndarray):
    """(structure names, pixel centres x, pixel centres y, code per pixel with -1 off the tissue)."""
    acr, codes = np.unique(names, return_inverse=True)
    gx = np.arange(lo[0], hi[0], CCF_GRID_UM) + CCF_GRID_UM / 2
    gy = np.arange(lo[1], hi[1], CCF_GRID_UM) + CCF_GRID_UM / 2
    px = np.stack(np.meshgrid(gx, gy, indexing="ij"), axis=-1).reshape(-1, 2)
    d, nn = cKDTree(xy).query(px, k=min(CCF_K, len(xy)))
    lab = mode(codes[nn], axis=1, keepdims=False).mode
    return acr, gx, gy, np.where(d[:, 0] <= CCF_REACH_UM, lab, -1).reshape(len(gx), len(gy))


def ccf_boundaries(xy: np.ndarray, names: np.ndarray, lo: np.ndarray, hi: np.ndarray, main: str | None) -> dict:
    """Boundaries between registered CCF structures in section coordinates, with label positions."""
    acr, gx, gy, lab = parcel_grid(xy, names, lo, hi)
    main_code = int(np.flatnonzero(acr == main)[0]) if main is not None and main in acr else -2
    edges = []
    for (a, b), (ox, oy) in (((lab[:-1, :], lab[1:, :]), (CCF_GRID_UM / 2, 0.0)),
                             ((lab[:, :-1], lab[:, 1:]), (0.0, CCF_GRID_UM / 2))):
        i, j = np.nonzero((a != b) & (a >= 0) & (b >= 0))
        for ii, jj in zip(i, j, strict=True):
            la, lb = int(a[ii, jj]), int(b[ii, jj])
            edges.append([round(float(gx[ii] + ox), 1), round(float(gy[jj] + oy), 1), int(main_code in (la, lb))])
    labels = []
    for c in np.unique(lab[lab >= 0]):
        name = str(acr[c])
        ii, jj = np.nonzero(lab == c)
        if len(ii) < CCF_LABEL_MIN_PX or name == "unassigned":
            continue
        # The pixel of the structure nearest its centroid, so the label sits inside it.
        cx, cy = gx[ii].mean(), gy[jj].mean()
        k = int(np.argmin((gx[ii] - cx) ** 2 + (gy[jj] - cy) ** 2))
        labels.append([name, round(float(gx[ii[k]]), 1), round(float(gy[jj[k]]), 1), int(c == main_code)])
    return {"grid_um": CCF_GRID_UM, "main": main, "edges": edges, "labels": labels}


def view(ds, t: str, rng, names: np.ndarray) -> dict:
    is_t = ds.types.astype(str) == t
    secs, counts = np.unique(ds.section[is_t], return_counts=True)
    pmin = patch_min(counts[counts >= MIN_SECTION_CELLS])
    # The share at the type's cells over every section it is in, as r4_discrete takes it.
    shares, built = [], {}
    for s in secs[counts >= MIN_SECTION_CELLS]:
        m = np.flatnonzero(ds.section == s)
        S = Section(ds.native_um[m])
        tt = is_t[m]
        share = np.where(S.tissue, S.smooth(tt) / np.maximum(S.all, 1e-9), 0.0)
        p = S.pix[tt]
        shares.append(share[p[:, 0], p[:, 1]])
        built[s] = (m, S, tt, share)
    ref = float(np.median(np.concatenate(shares)))
    s = secs[np.argmax(counts)]
    m, S, tt, share = built[s]
    dom = S.tissue & (share >= DOMAIN_FRAC * ref)
    lab, nc = ndimage.label(dom)
    p = S.pix[tt]
    per = np.bincount(lab[p[:, 0], p[:, 1]], minlength=nc + 1)
    keep = np.flatnonzero(per >= pmin)
    dom = np.isin(lab, keep[keep > 0])
    edge = dom & ~ndimage.binary_erosion(dom)
    xy = ds.native_um[m]
    tx = xy[tt]
    lo = tx.min(axis=0) - PAD_UM
    hi = tx.max(axis=0) + PAD_UM
    win = np.all((xy >= lo) & (xy <= hi), axis=1) & ~tt
    bg = xy[win]
    if len(bg) > MAX_BG:
        bg = bg[rng.choice(len(bg), MAX_BG, replace=False)]
    ex = np.argwhere(edge) * GRID_UM + S.lo + GRID_UM / 2
    ex = ex[np.all((ex >= lo) & (ex <= hi), axis=1)]
    tn = names[is_t]
    tn = tn[tn != "unassigned"]
    vals, cnt = np.unique(tn, return_counts=True)
    main = str(vals[np.argmax(cnt)]) if len(vals) else None
    near = np.all((xy >= lo - 200) & (xy <= hi + 200), axis=1)
    return {"type": t, "label": ds.name(t), "section": str(s), "n_type_in_section": int(tt.sum()),
            "lo": lo.round(1).tolist(), "hi": hi.round(1).tolist(), "grid_um": GRID_UM,
            "type_cells": tx.round(1).tolist(), "other_cells": bg.round(1).tolist(), "edge": ex.round(1).tolist(),
            "ccf": ccf_boundaries(xy[near], names[m][near], lo, hi, main)}


def main() -> int:
    rng = np.random.default_rng(0)
    out = []
    by_level: dict[str, list[str]] = {}
    for level, prefix, _why in EXAMPLES:
        by_level.setdefault(level, []).append(prefix)
    for level, prefixes in by_level.items():
        ds = load(DATASET, level)
        structures = scoring._terms(ds).names_at(ds.parcellation_index, profile(ds, level).region_level)
        by_name = {ds.name(t): t for t in np.unique(ds.types.astype(str))}
        for prefix in prefixes:
            t = next((t for n, t in by_name.items() if n.startswith(prefix)), None)
            if t:
                v = view(ds, t, rng, structures)
                out.append(v)
                print(v["label"], v["section"], v["n_type_in_section"], "cells,", len(v["edge"]), "edge pixels,",
                      "CCF", v["ccf"]["main"], [lb[0] for lb in v["ccf"]["labels"]], flush=True)
    write("r4_views.json", {"dataset": DATASET, "views": out})
    return 0


if __name__ == "__main__":
    sys.exit(main())
