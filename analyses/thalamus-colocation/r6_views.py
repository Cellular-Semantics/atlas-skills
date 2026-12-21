"""Section maps for report 6: every unit's domain in its own colour.

    packages/cell-positions/.venv/bin/python analyses/thalamus-colocation/r6_views.py

Reads results/r6_nesting.json for the units and their pairs, redraws each
unit's domain (report 4's threshold) in each section, and writes per section
the domains as run-length rows on a VIEW_GRID_UM grid with their edge pixels,
every cell of the units with the units it belongs to, a sample of the other
cells, each pair's relation there, and the CCF thalamic nuclei as the cells'
registered labels place them (report 4's method, r4_views.ccf_boundaries),
with every structure outside the thalamus merged into one, so only the
nuclei's boundaries and the thalamus's outline are drawn. Colours are assigned
once per unit, so a unit keeps its colour in every section: units whose
domains touch anywhere (within TOUCH_UM) get different ones where the palette
allows. Writes results/r6_views.json.
"""

from __future__ import annotations

import sys
from collections import defaultdict
from itertools import combinations
from pathlib import Path

import numpy as np
from scipy import ndimage

sys.path.insert(0, str(Path(__file__).parent))
from common import profile, read, write
from r4_discrete import DATASET, GRID_UM
from r4_views import ccf_boundaries, parcel_grid
from r6_nesting import DOMAIN_FRACS, domains, relation, setup

from cell_positions import scoring

VIEW_GRID_UM = 20.0
STEP = round(VIEW_GRID_UM / GRID_UM)
PAD_UM = 300.0
MAX_BG = 15000
TOUCH_UM = 30.0
N_COLOURS = 8
OUTSIDE = "~outside"
#: A nucleus piece smaller than this many CCF grid pixels (20 µm) is a registration sliver: no label.
MIN_PARCEL_PX = 6


def touches(a, b) -> bool:
    """Whether two components come within TOUCH_UM of each other."""
    g = round(TOUCH_UM / GRID_UM)
    y0, x0 = max(a.y0, b.y0) - g, max(a.x0, b.x0) - g
    y1 = min(a.y0 + a.mask.shape[0], b.y0 + b.mask.shape[0]) + g
    x1 = min(a.x0 + a.mask.shape[1], b.x0 + b.mask.shape[1]) + g
    if y0 >= y1 or x0 >= x1:
        return False
    uy0, ux0 = min(a.y0, b.y0) - g, min(a.x0, b.x0) - g
    uy1 = max(a.y0 + a.mask.shape[0], b.y0 + b.mask.shape[0]) + g
    ux1 = max(a.x0 + a.mask.shape[1], b.x0 + b.mask.shape[1]) + g
    A = np.zeros((uy1 - uy0, ux1 - ux0), dtype=bool)
    B = np.zeros_like(A)
    A[a.y0 - uy0:a.y0 - uy0 + a.mask.shape[0], a.x0 - ux0:a.x0 - ux0 + a.mask.shape[1]] = a.mask
    B[b.y0 - uy0:b.y0 - uy0 + b.mask.shape[0], b.x0 - ux0:b.x0 - ux0 + b.mask.shape[1]] = b.mask
    return bool((ndimage.binary_dilation(A, iterations=g) & B).any())


def parcel_labels(xy: np.ndarray, names: np.ndarray, lo: np.ndarray, hi: np.ndarray) -> list:
    """One label per separate piece of each nucleus: [name, x, y, inner radius µm], relative to lo.

    Placed at the piece's point furthest from its edge, so the label sits in the middle of the
    piece even where the piece is curved or thin.
    """
    acr, gx, gy, lab = parcel_grid(xy, names, lo, hi)
    out = []
    for c in np.unique(lab[lab >= 0]):
        name = str(acr[c])
        if name == OUTSIDE or name.endswith("unassigned"):
            continue
        pieces, n = ndimage.label(lab == c)
        for k in range(1, n + 1):
            piece = pieces == k
            if piece.sum() < MIN_PARCEL_PX:
                continue
            depth = ndimage.distance_transform_edt(np.pad(piece, 1))[1:-1, 1:-1]
            i, j = np.unravel_index(int(np.argmax(depth)), depth.shape)
            out.append([name, round(float(gx[i] - lo[0]), 1), round(float(gy[j] - lo[1]), 1),
                        round(float(depth[i, j]) * float(gx[1] - gx[0]), 0)])
    return out


def colour(n: int, edges: set[tuple[int, int]], order: list[int]) -> list[int]:
    """Greedy colouring; where every colour is taken by a neighbour, the least used among them."""
    nb = defaultdict(set)
    for a, b in edges:
        nb[a].add(b)
        nb[b].add(a)
    col = [-1] * n
    for u in sorted(order, key=lambda u: -len(nb[u])):
        used = [0] * N_COLOURS
        for v in nb[u]:
            if col[v] >= 0:
                used[col[v]] += 1
        col[u] = int(np.argmin(used))
    return col


def encode(c, lo_px: np.ndarray) -> dict:
    """A component as runs and edge pixels on the view grid, relative to the window's corner."""
    m = c.mask
    ys, xs = np.nonzero(m)
    gy = (ys + c.y0 - lo_px[0]) // STEP
    gx = (xs + c.x0 - lo_px[1]) // STEP
    cells = np.unique(np.c_[gy, gx], axis=0)
    g = np.zeros((cells[:, 0].max() + 1, cells[:, 1].max() + 1), dtype=bool)
    g[cells[:, 0], cells[:, 1]] = True
    edge = g & ~ndimage.binary_erosion(g, border_value=0)
    runs = []
    for i in np.unique(cells[:, 0]):
        row = np.flatnonzero(g[i])
        breaks = np.flatnonzero(np.diff(row) > 1)
        starts = np.r_[row[0], row[breaks + 1]]
        ends = np.r_[row[breaks], row[-1]]
        runs += [[int(i), int(s), int(e - s + 1)] for s, e in zip(starts, ends, strict=True)]
    # The label goes on the domain pixel nearest its centroid, so it sits inside.
    k = int(np.argmin((cells[:, 0] - cells[:, 0].mean()) ** 2 + (cells[:, 1] - cells[:, 1].mean()) ** 2))
    return {"side": c.side, "runs": runs, "edge": np.argwhere(edge).tolist(), "label_at": cells[k].tolist()}


def main() -> int:
    doc = read("r6_nesting.json")
    units = doc["units"]
    ds, ds_sup, _, sections, sec_of = setup()
    rng = np.random.default_rng(0)
    frac = DOMAIN_FRACS[0]
    # CCF thalamic nuclei only (the census's structures); every other structure is one "outside".
    nuclei = {s["structure"] for s in read(f"r1_census.{DATASET}.cluster.json")["structures"]}
    names = scoring._terms(ds).names_at(ds.parcellation_index, profile(ds, "cluster").region_level)
    th_names = np.where(np.isin(names, list(nuclei)), names, OUTSIDE)
    doms = []
    for u in units:
        d = ds_sup if u["level"] == "supertype" else ds
        doms.append(domains(d, sections, sec_of, d.types.astype(str) == u["type"], frac))
        print(u["label"], len(doms[-1]), "sections", flush=True)
    idx = {u["type"]: i for i, u in enumerate(units)}
    edges = set()
    for a, b in combinations(range(len(units)), 2):
        for s in doms[a].keys() & doms[b].keys():
            if any(touches(x, y) for x in doms[a][s] for y in doms[b][s]):
                edges.add((a, b))
                break
    col = colour(len(units), edges, list(range(len(units))))
    # Per cell, its top-level unit (its supertype when that is one, else its own cluster) and
    # its cluster when that is a unit inside a supertype; -1 where none.
    cl_t, sup_t = ds.types.astype(str), ds_sup.types.astype(str)
    top_of = {u["type"]: i for i, u in enumerate(units) if u["tier"] == "top"}
    within_of = {u["type"]: i for i, u in enumerate(units) if u["tier"] == "within"}
    top_cell = np.array([top_of.get(s, top_of.get(c, -1)) for s, c in zip(sup_t, cl_t, strict=True)])
    within_cell = np.array([within_of.get(c, -1) for c in cl_t])
    # Each listed pair's relation per section, for jumping to where it happens.
    pair_secs = {}
    for p in doc["pairs"][str(frac)]:
        a, b = idx[p["a"]], idx[p["b"]]
        per = []
        for s in sorted(doms[a].keys() & doms[b].keys()):
            rels = [r for x in doms[a][s] for y in doms[b][s] if (r := relation(x, y)) not in (None, "abut")]
            if rels:
                per.append([s, max(rels, key=lambda r: r == "partial")])
        pair_secs[f"{p['a']}|{p['b']}"] = per
    views = []
    all_secs = sorted({s for d in doms for s in d})
    for s in all_secs:
        key = next(k for k in sections if str(k) == s)
        S, m = sections[key], sec_of[key]
        boxes = [(c.y0, c.x0, c.y0 + c.mask.shape[0], c.x0 + c.mask.shape[1]) for d in doms if s in d for c in d[s]]
        b = np.array(boxes)
        pad = round(PAD_UM / GRID_UM)
        lo_px = np.array([b[:, 0].min() - pad, b[:, 1].min() - pad])
        hi_px = np.array([b[:, 2].max() + pad, b[:, 3].max() + pad])
        lo = S.lo + lo_px * GRID_UM
        hi = S.lo + hi_px * GRID_UM
        xy = ds.native_um[m]
        win = np.all((xy >= lo) & (xy <= hi), axis=1)
        in_unit = win & ((top_cell[m] >= 0) | (within_cell[m] >= 0))
        unit_cells = np.c_[(xy[in_unit] - lo).round(0), top_cell[m][in_unit], within_cell[m][in_unit]].astype(int)
        bg = xy[win & ~in_unit]
        if len(bg) > MAX_BG:
            bg = bg[rng.choice(len(bg), MAX_BG, replace=False)]
        h = ds.has_ccf[m]
        ap = float(np.median(ds.ccf_um[m][h][:, 0])) if h.any() else None
        # Boundaries from registered cells only; a margin so the window's edge pixels have neighbours.
        near = h & np.all((xy >= lo - 200) & (xy <= hi + 200), axis=1)
        ccf = ccf_boundaries(xy[near], th_names[m][near], lo, hi, None)
        ccf = {"grid_um": ccf["grid_um"],
               "edges": [[round(x - lo[0], 1), round(y - lo[1], 1)] for x, y, _ in ccf["edges"]],
               "labels": parcel_labels(xy[near], th_names[m][near], lo, hi)}
        views.append({"section": s, "ap_um": None if ap is None else round(ap, 0),
                      "lo": lo.round(1).tolist(), "hi": hi.round(1).tolist(), "grid_um": VIEW_GRID_UM, "ccf": ccf,
                      "cells": (bg - lo).round(0).astype(int).tolist(),
                      # [x, y, top-level unit, unit inside a supertype], all the units' cells in the window.
                      "unit_cells": unit_cells.tolist(),
                      "domains": [dict(encode(c, lo_px), u=i) for i, d in enumerate(doms) if s in d for c in d[s]]})
    views.sort(key=lambda v: (v["ap_um"] is None, v["ap_um"] or 0))
    write("r6_views.json", {"dataset": doc["dataset"], "domain_frac": frac, "n_colours": N_COLOURS,
                            "colour": col, "touching": sorted(edges), "pair_sections": pair_secs, "views": views})
    print(len(views), "sections;", len(edges), "touching pairs;", "colours used", len(set(col)), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
