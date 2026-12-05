"""Report 2: within a nucleus, do its specific types intermingle or divide it?

    packages/cell-positions/.venv/bin/python analyses/thalamus-colocation/r2_nuclei.py

Needs results/r1_census.*.cluster.json (r1_census.py) and the cluster-level
calibrations. A nucleus is studied when at least two neuronal clusters are
specific to it in either dataset; its type set is the union, scored in both.
Per nucleus and dataset:

- territory (Layer 1) for every pair, with the cluster calibration;
- neighbour enrichment (Layer 2, local baseline) from one neighbour matrix
  over every studied type;
- mixing inside the nucleus: each cell's k nearest neighbours among the set's
  cells painted in the nucleus in its own section, as a type x type count,
  over what random labels would give (the labels shuffled within each
  section, N_PERM times). A ratio of 1 is random mixing; same-type ratios
  above 1 with cross-type ratios below 1 is a nucleus divided between types;
- position: each cell's rank along AP, DV and distance from the midline among
  the nucleus's own voxels (0 = the nucleus's anterior / dorsal / medial edge),
  per type median and quartiles, and the share of position variance explained
  by type (Kruskal-Wallis epsilon squared) per axis;
- for the figures, up to four sections through the nucleus: the set's cells
  in CCF (ML, DV) and the outlines of every structure in the window.
Writes results/r2_nuclei.json.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
from scipy.spatial import cKDTree
from scipy.stats import kruskal

sys.path.insert(0, str(Path(__file__).parent))
from common import DATASETS, calibration, load, profile, read, write

from cell_positions import scoring
from cell_positions.ccf import MIDLINE_ML_UM, load_volume
from cell_positions.territory import Scorer

LEVEL = "cluster"
K = 10
N_PERM = 50
MIN_TYPES = 2
N_SECTIONS = 4
MAX_POINTS = 5000
MARGIN_UM = 300.0


def studied_nuclei() -> dict[str, list[str]]:
    sets: dict[str, set[str]] = {}
    for dataset in DATASETS:
        for r in read(f"r1_census.{dataset}.{LEVEL}.json")["rows"]:
            if r["category"] == "specific" and r["neuronal"]:
                sets.setdefault(r["structure"], set()).add(r["type"])
    return {s: sorted(t) for s, t in sorted(sets.items()) if len(t) >= MIN_TYPES}


def mixing(xy, labels, sections, n_types, rng) -> dict:
    """Type x type kNN counts among the set's cells, observed and under label shuffles."""
    obs = np.zeros((n_types, n_types))
    perm = np.zeros((N_PERM, n_types, n_types))
    for sec in np.unique(sections):
        m = sections == sec
        if m.sum() <= K:
            continue
        nn = cKDTree(xy[m]).query(xy[m], k=K + 1)[1][:, 1:]
        lab = labels[m]

        def count(lb, nn=nn):
            return np.bincount(np.repeat(lb, K) * n_types + lb[nn].ravel(),
                               minlength=n_types * n_types).reshape(n_types, n_types)
        obs += count(lab)
        for p in range(N_PERM):
            perm[p] += count(rng.permutation(lab))
    mean = perm.mean(axis=0)
    sd = perm.std(axis=0, ddof=1)
    with np.errstate(divide="ignore", invalid="ignore"):
        ratio = np.where(mean > 0, obs / mean, np.nan)
        z = np.where(sd > 0, (obs - mean) / sd, np.nan)
    same = np.trace(obs) / obs.sum() if obs.sum() else np.nan
    same_null = np.trace(mean) / mean.sum() if mean.sum() else np.nan
    return {"ratio": ratio, "z": z, "observed": obs, "same_type_share": same, "same_type_share_null": same_null}


def outlines(labels2d: np.ndarray) -> list[list[int]]:
    """Pixels where the label changes to the right or below: [row, col, label]."""
    out = []
    right = labels2d[:, :-1] != labels2d[:, 1:]
    down = labels2d[:-1, :] != labels2d[1:, :]
    for r, c in zip(*np.nonzero(right), strict=True):
        out.append([int(r), int(c), int(labels2d[r, c])])
    for r, c in zip(*np.nonzero(down), strict=True):
        out.append([int(r), int(c), int(labels2d[r, c])])
    return out


def nucleus_doc(ds, prof, cal, scorer, terms, vol, nucleus, types, matrix, rng):
    res = vol.resolution_um
    idx, _how = terms.indices(nucleus)
    mask = np.isin(vol.labels, np.fromiter(idx, dtype=vol.labels.dtype))
    vox = np.argwhere(mask) * res  # (AP, DV, ML) µm
    vox_side = np.abs(vox[:, 2] - MIDLINE_ML_UM)
    has = ds.has_ccf & np.isfinite(ds.parcellation_index)
    names = terms.names_at(ds.parcellation_index, prof.region_level)
    t_all = ds.types.astype(str)
    code = {t: i for i, t in enumerate(types)}
    n = len(types)
    in_set = np.isin(t_all, types) & has
    inside = in_set & (names == nucleus)
    lab = np.fromiter((code[t] for t in t_all[inside]), dtype=np.int64, count=int(inside.sum()))

    # Position along the nucleus's own axes.
    ccf = ds.ccf_um[inside]
    pos = {"AP": np.searchsorted(np.sort(vox[:, 0]), ccf[:, 0]) / len(vox),
           "DV": np.searchsorted(np.sort(vox[:, 1]), ccf[:, 1]) / len(vox),
           "midline": np.searchsorted(np.sort(vox_side), np.abs(ccf[:, 2] - MIDLINE_ML_UM)) / len(vox)}
    axes = {}
    for ax, v in pos.items():
        groups = [v[lab == i] for i in range(n) if (lab == i).sum() >= 10]
        eps = None
        if len(groups) >= 2:
            h = kruskal(*groups).statistic
            eps = float(h / (len(v) - 1))
        axes[ax] = {"epsilon2": eps,
                    "per_type": [None if (lab == i).sum() < 10 else
                                 [round(float(np.percentile(v[lab == i], q)), 3) for q in (25, 50, 75)]
                                 for i in range(n)]}

    mix = mixing(ds.native_um[inside], lab, ds.section[inside], n, rng)

    # Layer 1 for every pair; Layer 2 from the shared matrix.
    l1 = [[None] * n for _ in range(n)]
    for i in range(n):
        for j in range(i + 1, n):
            r = scorer.score(types[i], types[j])
            l1[i][j] = {k: r.get(k) for k in ("category", "scale_um", "BC_norm", "norm_contain_a_in_b",
                                             "norm_contain_b_in_a")}
    mi = [matrix["index"][t] for t in types]
    l2 = {k: [[matrix[k][a][b] for b in mi] for a in mi] for k in ("clq", "null_z", "category", "n_pairs_observed")}

    # Sections for the figures: the ones with most of the set's cells inside, spread along AP.
    secs, counts = np.unique(ds.section[inside], return_counts=True)
    keep = secs[counts >= 20]
    ap_of = {s: float(np.median(ds.ccf_um[inside & (ds.section == s), 0])) for s in keep}
    chosen = []
    if len(keep):
        order = sorted(keep, key=lambda s: ap_of[s])
        picks = np.unique(np.linspace(0, len(order) - 1, min(N_SECTIONS, len(order))).round().astype(int))
        chosen = [order[p] for p in picks]
    lo = vox.min(axis=0) - MARGIN_UM
    hi = vox.max(axis=0) + MARGIN_UM
    views = []
    for s in chosen:
        m = in_set & (ds.section == s)
        c = ds.ccf_um[m]
        near = np.all((c[:, 1:] >= lo[1:]) & (c[:, 1:] <= hi[1:]), axis=1)
        c, tl = c[near], t_all[m][near]
        if len(c) > MAX_POINTS:
            pick = rng.choice(len(c), MAX_POINTS, replace=False)
            c, tl = c[pick], tl[pick]
        ap = ap_of[s]
        api = round(ap / res)
        r0, r1 = int(lo[1] // res), int(hi[1] // res) + 1
        c0, c1 = int(lo[2] // res), int(hi[2] // res) + 1
        sl = vol.labels[api, r0:r1, c0:c1].astype(np.int64)
        nuc = np.isin(sl, list(idx))
        acr = terms.names_at(np.unique(sl).astype(float), prof.region_level)
        views.append({"section": str(s), "ap_um": round(ap), "dv0_um": r0 * res, "ml0_um": c0 * res, "res_um": res,
                      "shape": list(sl.shape), "edges": outlines(sl), "nucleus_edges": outlines(nuc.astype(np.int64)),
                      "labels": {int(v): str(a) for v, a in zip(np.unique(sl), acr, strict=True)},
                      "cells": [[round(float(x[2])), round(float(x[1])), code[t]] for x, t in zip(c, tl, strict=True)]})

    def r(a, d):
        return [[None if (v is None or (isinstance(v, float) and np.isnan(v))) else round(float(v), d) for v in row]
                for row in a]
    return {"nucleus": nucleus, "n_inside": int(inside.sum()),
            "types": [{"type": t, "label": ds.name(t), "n_inside": int((lab == i).sum()),
                       "n_total": int(((t_all == t) & has).sum())} for i, t in enumerate(types)],
            "positions": axes, "layer1": l1, "layer2": l2,
            "mixing": {"ratio": r(mix["ratio"], 3), "z": r(mix["z"], 2), "observed": mix["observed"].astype(int).tolist(),
                       "same_type_share": round(float(mix["same_type_share"]), 4),
                       "same_type_share_null": round(float(mix["same_type_share_null"]), 4)},
            "views": views}


def main() -> int:
    nuclei = studied_nuclei()
    print("nuclei:", {k: len(v) for k, v in nuclei.items()}, flush=True)
    all_types = sorted({t for ts in nuclei.values() for t in ts})
    out = {"level": LEVEL, "k": K, "n_perm": N_PERM, "nuclei": list(nuclei), "datasets": {}}
    for dataset in DATASETS:
        ds = load(dataset, LEVEL)
        prof = profile(ds, LEVEL)
        cal = calibration(dataset, LEVEL)
        scorer = Scorer(ds, scoring.profile_from_calibration(cal, ds), cal, region_names=scoring._cell_regions(ds, prof))
        terms = scoring._terms(ds)
        block = ds.ccf_files()["annotation_volume"]
        vol = load_volume(ds.ref_path(block["path"]), block["resolution_um"])
        present = [t for t in all_types if t in set(np.unique(ds.types.astype(str)))]
        print(dataset, "neighbour matrix over", len(present), "types", flush=True)
        m = scoring.run_neighbour_matrix(ds, prof, present)
        matrix = {k: m[k] for k in ("clq", "null_z", "category", "n_pairs_observed")}
        matrix["index"] = {t["type"]: i for i, t in enumerate(m["types"])}
        rng = np.random.default_rng(0)
        docs = []
        for nucleus, types in nuclei.items():
            types = [t for t in types if t in matrix["index"]]
            if len(types) < MIN_TYPES:
                continue
            d = nucleus_doc(ds, prof, cal, scorer, terms, vol, nucleus, types, matrix, rng)
            docs.append(d)
            eps = {a: (None if v["epsilon2"] is None else round(v["epsilon2"], 3)) for a, v in d["positions"].items()}
            print(f"  {nucleus:6} types {len(types):2} inside {d['n_inside']:6} same-type share "
                  f"{d['mixing']['same_type_share']:.3f} (random {d['mixing']['same_type_share_null']:.3f}) eps2 {eps}",
                  flush=True)
        out["datasets"][dataset] = {"profile_id": prof.profile_id, "nuclei": docs}
    write("r2_nuclei.json", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
