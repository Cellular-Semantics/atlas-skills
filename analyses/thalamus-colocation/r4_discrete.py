"""Report 4: is a type's pattern discrete (a domain with a sharp edge) or broad?

    packages/cell-positions/.venv/bin/python analyses/thalamus-colocation/r4_discrete.py [--examples]

Registration-free: everything is measured in each section's own coordinates,
so CCF registration error (about 100 µm) does not blur the edges. Per type
and section:

1. The type's share of all cells as a smooth surface: both counted on a
   GRID_UM grid and smoothed with a Gaussian of SIGMA_UM; share = type / all,
   where there is tissue (all-cell density at least TISSUE_FRAC of the
   section's median over occupied pixels).
2. The type's domain: tissue where its share is at least DOMAIN_FRAC of the
   median share at the type's own cells (pooled over sections).
3. Signed distance of every cell from the domain edge (negative inside), and
   the type's share of all cells in distance bins, pooled over sections.

Summaries: fraction of the type's cells inside its domain; the domain's
share of the tissue (in the sections the type is in); contrast (share inside
over share beyond 200 µm); the distance outside at which the share falls
below 10% of its inside level; the thickest domain component's thickness
(nucleus versus sheet); and how the domain lines up with the type's main CCF
structure, by the cells' own registered labels: purity (domain cells painted
in it) and coverage (its cells inside the domain).

--examples runs the hand-picked examples only. Writes results/r4_discrete.json.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
from scipy import ndimage

sys.path.insert(0, str(Path(__file__).parent))
from common import is_neuronal, load, profile, read, write

from cell_positions import scoring

DATASET = "yao2023-wmb-merfish"
GRID_UM = 10.0
SIGMA_UM = 50.0
#: A domain component counts as a patch with at least this many of the type's cells
#: (smaller ones are a scattered cell's own bump in the surface): a quarter of the
#: type's median cells per section, between 5 and 20, so that a small cluster's
#: patch is not judged by a large type's standard.
MIN_PATCH_CELLS = 20
MIN_PATCH_FLOOR = 5


def patch_min(cells_per_section: np.ndarray) -> int:
    return int(np.clip(round(0.25 * float(np.median(cells_per_section))), MIN_PATCH_FLOOR, MIN_PATCH_CELLS))
TISSUE_FRAC = 0.05
DOMAIN_FRAC = 0.5
MIN_SECTION_CELLS = 10
MARGIN_UM = 1500.0
EDGES = np.array([-300, -200, -100, -50, -25, 0, 25, 50, 75, 100, 150, 200, 300, 400, 600, 1000, 2000], dtype=float)
FAR_UM = 200.0

#: (level, name prefix, why it is here)
EXAMPLES = [
    ("cluster", "2586 MH Tac2 Glut_2", "discrete: MH"),
    ("cluster", "2614 AD Serpinb7 Glut_1", "discrete: AD"),
    ("cluster", "1604 RT-ZI Gnb3 Gaba_5", "discrete: RT (the bulk cluster)"),
    ("cluster", "2650 TH Prkcd Grin2c Glut_2", "discrete: LGd"),
    ("cluster", "2621 PVT-PT Ntrk1 Glut_2", "discrete: PVT"),
    ("cluster", "2608 LH Pou4f1 Sox1 Glut_3", "discrete: LH"),
    ("cluster", "2616 AV Col27a1 Glut_1", "discrete: AV"),
    ("cluster", "2648 TH Prkcd Grin2c Glut_1", "broad within TH: VPM, PO, VPL ..."),
    ("cluster", "2683 TH Prkcd Grin2c Glut_13", "broad within TH: VAL, VM, LD ..."),
    ("supertype", "0872 SCsg Gabrr2 Gaba_1", "broad, beyond TH: SC, LGd, LP"),
    ("supertype", "0030 L2/3 IT CTX Glut_2", "discrete but a sheet: cortical layer 2/3"),
    ("supertype", "0267 STR D1 Gaba_3", "large domain: striatum"),
    ("supertype", "1160 Astro-NT NN_2", "broad: astrocytes"),
    ("supertype", "1194 Microglia NN_1", "broad: microglia"),
]


class Section:
    """One section's grid, all-cell density and tissue mask, built once."""

    def __init__(self, xy: np.ndarray):
        self.lo = xy.min(axis=0) - MARGIN_UM
        hi = xy.max(axis=0) + MARGIN_UM
        self.shape = tuple(np.ceil((hi - self.lo) / GRID_UM).astype(int))
        self.pix = np.floor((xy - self.lo) / GRID_UM).astype(np.int64)
        self.all = self.smooth(np.ones(len(xy), dtype=bool))
        occ = self.all[self.all > 0]
        self.tissue = self.all >= TISSUE_FRAC * np.median(occ) if len(occ) else self.all > 0

    def smooth(self, mask: np.ndarray) -> np.ndarray:
        img = np.zeros(self.shape)
        np.add.at(img, (self.pix[mask, 0], self.pix[mask, 1]), 1.0)
        return ndimage.gaussian_filter(img, SIGMA_UM / GRID_UM)


def type_profile(ds, sections: dict, sec_of: np.ndarray, idx_in_sec: np.ndarray, t: str, main_names: np.ndarray,
                 keep_map: bool = False) -> dict | None:
    is_t = ds.types.astype(str) == t
    secs, counts = np.unique(ds.section[is_t], return_counts=True)
    keep_s = counts >= MIN_SECTION_CELLS
    secs = secs[keep_s]
    if len(secs) == 0:
        return None
    pmin = patch_min(counts[keep_s])
    # Pass 1: the share surface per section and the share at the type's cells.
    surf, at_cells = {}, []
    for s in secs:
        S = sections[s]
        m = sec_of[s]
        tt = is_t[m]
        share = np.where(S.tissue, S.smooth(tt) / np.maximum(S.all, 1e-9), 0.0)
        surf[s] = share
        p = S.pix[tt]
        at_cells.append(share[p[:, 0], p[:, 1]])
    ref = float(np.median(np.concatenate(at_cells)))
    nb = len(EDGES) - 1
    n_t, n_all = np.zeros(nb + 2), np.zeros(nb + 2)
    inside_t = total_t = 0
    dom_px = tis_px = 0
    thick = 0.0
    n_comp, elong = [], []
    main = None
    names_t = main_names[is_t]
    vals, cnt = np.unique(names_t[names_t != "unassigned"], return_counts=True)
    if len(vals):
        main = str(vals[np.argmax(cnt)])
    pur_num = pur_den = cov_num = cov_den = 0
    maps = []
    for s in secs:
        S = sections[s]
        m = sec_of[s]
        dom = S.tissue & (surf[s] >= DOMAIN_FRAC * ref)
        if dom.any():
            # Keep components that hold at least pmin of the type's cells.
            lab, nc = ndimage.label(dom)
            p = S.pix[is_t[m]]
            per = np.bincount(lab[p[:, 0], p[:, 1]], minlength=nc + 1)
            keep = np.flatnonzero(per >= pmin)
            dom = np.isin(lab, keep[keep > 0])
        if dom.any():
            inner = ndimage.distance_transform_edt(dom) * GRID_UM
            outer = ndimage.distance_transform_edt(~dom) * GRID_UM
            d = np.where(dom, -inner, outer)
            lab, nc = ndimage.label(dom)
            n_comp.append(nc)
            thick = max(thick, 2 * float(inner.max()))
            # Largest patch: its area over that of a disc as thick as it is. About 1 for a
            # round nucleus, large for a sheet such as a cortical layer.
            sizes = np.bincount(lab.ravel())[1:]
            big = int(np.argmax(sizes)) + 1
            t_big = 2 * float(inner[lab == big].max())
            if t_big > 0:
                elong.append(sizes[big - 1] * GRID_UM ** 2 / (np.pi * t_big ** 2 / 4))
        else:
            d = np.full(S.shape, np.inf)
            n_comp.append(0)
        dom_px += int(dom.sum())
        tis_px += int(S.tissue.sum())
        dc = d[S.pix[:, 0], S.pix[:, 1]]
        b = np.digitize(dc, EDGES)
        tt = is_t[m]
        n_t += np.bincount(b[tt], minlength=nb + 2)
        n_all += np.bincount(b, minlength=nb + 2)
        inside_t += int((dc[tt] <= 0).sum())
        total_t += int(tt.sum())
        if main is not None:
            nm = main_names[m]
            ins = dc <= 0
            pur_num += int((ins & (nm == main)).sum())
            pur_den += int(ins.sum())
            cov_num += int((ins & (nm == main)).sum())
            cov_den += int((nm == main).sum())
        if keep_map:
            maps.append((s, S, dom, tt))
    with np.errstate(divide="ignore", invalid="ignore"):
        share_bin = np.where(n_all > 0, n_t / n_all, np.nan)
    inside_share = n_t[: np.searchsorted(EDGES, 0) + 1].sum() / max(n_all[: np.searchsorted(EDGES, 0) + 1].sum(), 1)
    far = np.r_[False, EDGES[:-1] >= FAR_UM, True]
    far_share = n_t[far].sum() / max(n_all[far].sum(), 1)
    drop = None
    for k in range(np.searchsorted(EDGES, 0) + 1, nb + 1):
        if np.isfinite(share_bin[k]) and share_bin[k] < 0.1 * inside_share:
            drop = float(EDGES[k - 1])
            break
    out = {"type": t, "label": ds.name(t), "n_cells": int(is_t.sum()), "n_sections": len(secs),
           "min_patch_cells": pmin,
           "share_at_cells": round(ref, 4), "frac_in_domain": round(inside_t / max(total_t, 1), 4),
           "domain_tissue_frac": round(dom_px / max(tis_px, 1), 4),
           "domain_mm2_per_section": round(dom_px * (GRID_UM / 1000) ** 2 / len(secs), 4),
           "inside_share": round(float(inside_share), 4), "far_share": round(float(far_share), 5),
           # No type cells beyond FAR_UM: contrast without bound, written as null.
           "contrast": None if far_share == 0 else round(float(inside_share / far_share), 1),
           "contrast_unbounded": bool(far_share == 0 and inside_share > 0),
           "drop_to_10pct_um": drop, "thickness_um": round(thick, 0),
           "components_per_section": round(float(np.mean(n_comp)), 2),
           "elongation": round(float(np.median(elong)), 2) if elong else None,
           "main_structure": main,
           "domain_purity": None if not pur_den else round(pur_num / pur_den, 4),
           "structure_coverage": None if not cov_den else round(cov_num / cov_den, 4),
           "profile": {"edges_um": EDGES.tolist(),
                       "share": [None if not np.isfinite(v) else round(float(v), 5) for v in share_bin],
                       "n_type": n_t.astype(int).tolist(), "n_all": n_all.astype(int).tolist()}}
    if keep_map:
        out["_maps"] = maps
    return out


def classify(r: dict) -> str:
    """Thresholds set by eye on the examples; the report shows the numbers behind them."""
    contrast = float("inf") if r["contrast_unbounded"] else (r["contrast"] or 0.0)
    if contrast >= 20 and r["frac_in_domain"] >= 0.6 and r["domain_tissue_frac"] <= 0.1:
        return "discrete"
    if contrast < 5 or r["domain_tissue_frac"] > 0.25 or r["frac_in_domain"] < 0.3:
        return "broad"
    return "graded"


def run(level: str, wanted: list[str]) -> list[dict]:
    ds = load(DATASET, level)
    prof = profile(ds, level)
    main_names = scoring._terms(ds).names_at(ds.parcellation_index, prof.region_level)
    sections, sec_of = {}, {}
    for s in np.unique(ds.section):
        m = np.flatnonzero(ds.section == s)
        sec_of[s] = m
        sections[s] = Section(ds.native_um[m])
    out = []
    for t in wanted:
        r = type_profile(ds, sections, sec_of, None, t, main_names)
        if r:
            r["level"] = level
            r["kind"] = classify(r)
            out.append(r)
            print(f"  {r['label'][:34]:34} {r['kind']:9} in-domain {r['frac_in_domain']:.2f} "
                  f"tissue {r['domain_tissue_frac']:.3f} contrast {r['contrast']} drop {r['drop_to_10pct_um']} "
                  f"thick {r['thickness_um']:.0f} elong {r['elongation']} main {r['main_structure']} purity {r['domain_purity']} "
                  f"coverage {r['structure_coverage']}", flush=True)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--examples", action="store_true")
    a = ap.parse_args()
    rows = []
    by_level: dict[str, list[tuple[str, str]]] = {}
    for level, prefix, why in EXAMPLES:
        by_level.setdefault(level, []).append((prefix, why))
    if not a.examples:
        census = read(f"r1_census.{DATASET}.cluster.json")
        th = sorted({r["type"] for r in census["rows"] if is_neuronal(r["label"])})
        by_level.setdefault("cluster", [])
    for level, items in by_level.items():
        ds_names = load(DATASET, level)
        names = {ds_names.name(t): t for t in np.unique(ds_names.types.astype(str))}
        wanted = []
        why_of = {}
        for prefix, why in items:
            hit = [t for n, t in names.items() if n.startswith(prefix)]
            if hit:
                wanted.append(hit[0])
                why_of[hit[0]] = why
        if level == "cluster" and not a.examples:
            wanted += [t for t in th if t not in wanted]
        del ds_names
        print(level, len(wanted), "types", flush=True)
        for r in run(level, wanted):
            r["example"] = why_of.get(r["type"])
            rows.append(r)
    write("r4_discrete.json", {"dataset": DATASET, "grid_um": GRID_UM, "sigma_um": SIGMA_UM,
                               "tissue_frac": TISSUE_FRAC, "domain_frac": DOMAIN_FRAC, "far_um": FAR_UM,
                               "rows": rows})
    return 0


if __name__ == "__main__":
    sys.exit(main())
