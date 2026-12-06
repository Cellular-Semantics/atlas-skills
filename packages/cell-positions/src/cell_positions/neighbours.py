"""Layer 2: are a's cells next to b's more than their shared region would make them?

Native section coordinates only, one section at a time (CCF z puts sections
~200 µm apart and is never used for neighbour distances); counts are pooled
across sections and specimens.

For a pair (a, b):

- ``clq_a_to_b``: the share of a's k nearest neighbours that are b, over b's
  *local* share: the share of b among all cells within ``shift_um`` of each a
  cell, averaged. A global share would call any two types of one region
  "enriched" next to each other.
- ``frac_a_with_b_within_r``: the share of a cells with a b cell within r.
- ``null_z``: the observed a→b neighbour count against a local baseline: every
  cell moved by a random vector of up to ``shift_um`` (Zhang et al. 2023),
  ``n_shifts`` times, recounting each time. Shifting keeps the regional mix
  and breaks only the fine arrangement.
- ``n_pairs_observed``: a→b k-nearest-neighbour edges; below ``min_pairs``
  the pair is not assessable.

One k-d tree per section per shift serves every pair being scored, so scoring
many pairs costs little more than scoring one. COZI (cozipy 0.1.4) was
considered for the core and does not fit: its baseline is a global label
permutation, and it allocates a cells x types matrix per permutation (4 GB at
Yao supertype level).
"""

from __future__ import annotations

import numpy as np
from scipy.spatial import cKDTree
from scipy.stats import norm
from statsmodels.stats.multitest import multipletests

from cell_positions.dataset import Dataset
from cell_positions.profile import Profile


def _disc(rng, n, radius):
    r = radius * np.sqrt(rng.random(n))
    t = 2 * np.pi * rng.random(n)
    return np.column_stack([r * np.cos(t), r * np.sin(t)])


def _section_counts(xy, codes, a_codes, b_codes, prof: Profile, observed: bool):
    """For each requested (a, b): kNN a→b edges, and when ``observed``, the a cells
    with a b cell within r and b's mean local share around a. Shifted repeats need
    the edges only."""
    tree = cKDTree(xy)
    partners: dict[int, set[int]] = {}
    for aa, bb in zip(a_codes, b_codes, strict=True):
        partners.setdefault(aa, set()).add(bb)
    out = {}
    for a, bs in partners.items():
        a_idx = np.flatnonzero(codes == a)
        if len(a_idx) == 0:
            continue
        nn_codes = codes[_knn(tree, xy, a_idx, prof.knn_k)]
        if observed:
            near_cell, near = _flat_balls(tree, xy[a_idx], prof.radius_um)
            win_cell, win = _flat_balls(tree, xy[a_idx], prof.shift_um)
            near_codes, win_codes = codes[near], codes[win]
            win_size = np.bincount(win_cell, minlength=len(a_idx))
        for b in bs:
            edges = int((nn_codes == b).sum())
            if not observed:
                out[(a, b)] = (edges, len(a_idx), 0, 0.0)
                continue
            # a != b, so a cell's own index never counts as a partner.
            near_b = np.bincount(near_cell, weights=near_codes == b, minlength=len(a_idx))
            win_b = np.bincount(win_cell, weights=win_codes == b, minlength=len(a_idx))
            share = np.divide(win_b, win_size, out=np.zeros(len(a_idx)), where=win_size > 0)
            out[(a, b)] = (edges, len(a_idx), int((near_b > 0).sum()), float(share.mean()))
    return out


def _knn(tree: cKDTree, xy: np.ndarray, own: np.ndarray, k: int) -> np.ndarray:
    """The k nearest neighbours of each cell ``xy[own]``, as indices into ``xy``,
    with the cell itself left out by index. Leaving out column 0 instead is
    wrong when cells share a position: a coincident cell can come first."""
    kk = min(k + 1, len(xy))
    nn = np.asarray(tree.query(xy[own], k=kk)[1]).reshape(len(own), kk)
    keep = nn != own[:, None]
    # The first kk - 1 that are not the cell itself, in distance order.
    order = np.argsort(~keep, axis=1, kind="stable")[:, :kk - 1]
    return np.take_along_axis(nn, order, axis=1)


def _flat_balls(tree: cKDTree, points: np.ndarray, radius: float):
    """Every (query cell, neighbour) pair within ``radius`` as two flat arrays:
    the query cell's position in ``points``, and the neighbour's index in the
    tree. One pass of numpy instead of a Python loop over cells."""
    balls = tree.query_ball_point(points, radius, return_sorted=False)
    sizes = np.fromiter((len(x) for x in balls), dtype=np.int64, count=len(balls))
    flat = np.fromiter((i for x in balls for i in x), dtype=np.int64, count=int(sizes.sum()))
    return np.repeat(np.arange(len(balls)), sizes), flat


def score_pairs(ds: Dataset, prof: Profile, pairs: list[tuple[str, str]], progress=None) -> list[dict]:
    names, codes = np.unique(ds.types.astype(str), return_inverse=True)
    pos = {n: i for i, n in enumerate(names)}
    wanted = [(a, b) for a, b in pairs if a in pos and b in pos]
    both_ways = sorted({(pos[a], pos[b]) for a, b in wanted} | {(pos[b], pos[a]) for a, b in wanted})
    a_codes = [x for x, _ in both_ways]
    b_codes = [y for _, y in both_ways]
    rng = np.random.default_rng(prof.seed)
    sections = np.unique(ds.section)
    obs = {p: np.zeros(4) for p in both_ways}  # edges, n_a, within_r, sum(local share * n_a)
    per_section = {p: [] for p in both_ways}
    null = {p: np.zeros(prof.n_shifts) for p in both_ways}
    for si, s in enumerate(sections):
        m = ds.section == s
        c = codes[m]
        present = set(np.unique(c))
        if not any(a in present and b in present for a, b in both_ways):
            continue
        xy = ds.native_um[m]
        counts = _section_counts(xy, c, a_codes, b_codes, prof, observed=True)
        for p, (e, n_a, w, loc) in counts.items():
            obs[p] += (e, n_a, w, loc * n_a)
            if n_a and loc > 0:
                per_section[p].append((e / (n_a * prof.knn_k)) / loc)
        for r in range(prof.n_shifts):
            jit = xy + _disc(rng, len(xy), prof.shift_um)
            shifted = _section_counts(jit, c, a_codes, b_codes, prof, observed=False)
            for p, (e, *_rest) in shifted.items():
                null[p][r] += e
        if progress and si % 10 == 0:
            progress(f"section {si + 1}/{len(sections)}")

    def one(a, b):
        p = (pos[a], pos[b])
        e, n_a, w, loc_sum = obs[p]
        sd = null[p].std(ddof=1) if prof.n_shifts > 1 else 0.0
        z = float((e - null[p].mean()) / sd) if sd > 0 else None
        local = loc_sum / n_a if n_a else 0.0
        clq = (e / (n_a * prof.knn_k)) / local if n_a and local > 0 else None
        disp = per_section[p]
        return {
            "clq": None if clq is None else round(float(clq), 4),
            "null_z": None if z is None else round(z, 3),
            "n_pairs_observed": int(e),
            "null_mean_pairs": round(float(null[p].mean()), 2),
            "frac_with_partner_within_r": round(float(w / n_a), 5) if n_a else None,
            "n_cells": int(n_a),
            "n_sections": len(disp),
            "section_clq_iqr": [round(float(np.percentile(disp, 25)), 4), round(float(np.percentile(disp, 75)), 4)]
            if len(disp) >= 2 else None,
        }

    rows = []
    for a, b in pairs:
        base = {"type_a": a, "type_b": b, "label_a": ds.name(a), "label_b": ds.name(b),
                "profile_id": prof.profile_id, "dataset_id": ds.dataset_id, "level": prof.level, "layer": 2,
                "scale_um": prof.radius_um}
        if a not in pos or b not in pos:
            rows.append({**base, "category": "not_assessable", "reason": "type has no cells in this dataset"})
            continue
        ab, ba = one(a, b), one(b, a)
        row = {**base, "knn_k": prof.knn_k, "radius_um": prof.radius_um, "baseline": f"random shift ≤{prof.shift_um:g} µm",
               "clq_a_to_b": ab["clq"], "clq_b_to_a": ba["clq"],
               "null_z": ab["null_z"], "null_z_b_to_a": ba["null_z"],
               "n_pairs_observed": ab["n_pairs_observed"], "n_pairs_observed_b_to_a": ba["n_pairs_observed"],
               "null_mean_pairs": ab["null_mean_pairs"],
               "frac_a_with_b_within_r": ab["frac_with_partner_within_r"],
               "frac_b_with_a_within_r": ba["frac_with_partner_within_r"],
               "n_a": ab["n_cells"], "n_b": ba["n_cells"], "n_sections": ab["n_sections"],
               "section_clq_iqr": ab["section_clq_iqr"]}
        row["category"] = _call(ab, prof)
        rows.append(row)
    _add_q(rows)
    return rows


def neighbour_matrix(ds: Dataset, prof: Profile, types: list[str], progress=None) -> dict:
    """Layer 2 for every ordered pair of ``types`` at once, as type x type arrays.

    The same quantities as ``score_pairs``, by the same definitions, with two
    differences: a's cells are counted in every section they occur in (not only
    sections holding a pair that was asked for), and the diagonal (a next to a,
    i.e. how much a type clumps beyond its local density) is included, with each
    cell left out of its own counts. No per-section spread is kept.
    """
    if len(set(types)) != len(types):
        dup = sorted({t for t in types if types.count(t) > 1})
        raise ValueError(f"types listed more than once: {dup}")
    s = len(types)
    pos = {t: i for i, t in enumerate(types)}
    names, inv = np.unique(ds.types.astype(str), return_inverse=True)
    codes = np.array([pos.get(n, -1) for n in names], dtype=np.int64)[inv]
    k = prof.knn_k
    edges = np.zeros((s, s))
    local = np.zeros((s, s))
    within = np.zeros((s, s))
    n_a = np.zeros(s)
    null = np.zeros((prof.n_shifts, s, s))
    rng = np.random.default_rng(prof.seed)
    sections = np.unique(ds.section)

    def pair_counts(a, b):
        return np.bincount(a * s + b, minlength=s * s).reshape(s, s)

    for si, sec in enumerate(sections):
        m = ds.section == sec
        c = codes[m]
        q = np.flatnonzero(c >= 0)
        if len(q) == 0 or len(c) <= k:
            continue
        xy = ds.native_um[m]
        cq = c[q]
        n_a += np.bincount(cq, minlength=s)
        tree = cKDTree(xy)
        nn = _knn(tree, xy, q, k)
        rows = np.repeat(cq, k)
        nc = c[nn].ravel()
        keep = nc >= 0
        edges += pair_counts(rows[keep], nc[keep])

        cell, nbr = _flat_balls(tree, xy[q], prof.shift_um)
        size = np.bincount(cell, minlength=len(q))
        nb = c[nbr]
        keep = (nb >= 0) & (nbr != q[cell])
        # Sum over a's cells of b's share of the window around each: one weighted count per (a, b).
        w = 1.0 / size[cell[keep]]
        local += np.bincount(cq[cell[keep]] * s + nb[keep], weights=w, minlength=s * s).reshape(s, s)

        cell, nbr = _flat_balls(tree, xy[q], prof.radius_um)
        nb = c[nbr]
        keep = (nb >= 0) & (nbr != q[cell])
        has = np.unique(cell[keep] * s + nb[keep])  # (cell, b) with at least one b within r
        within += np.bincount(cq[has // s] * s + has % s, minlength=s * s).reshape(s, s)

        for r in range(prof.n_shifts):
            jit = xy + _disc(rng, len(xy), prof.shift_um)
            nc = c[_knn(cKDTree(jit), jit, q, k)].ravel()
            keep = nc >= 0
            null[r] += pair_counts(rows[keep], nc[keep])
        if progress and si % 10 == 0:
            progress(f"section {si + 1}/{len(sections)}")

    with np.errstate(divide="ignore", invalid="ignore"):
        clq = np.where(local > 0, edges / (k * local), np.nan)
        sd = null.std(axis=0, ddof=1) if prof.n_shifts > 1 else np.zeros((s, s))
        z = np.where(sd > 0, (edges - null.mean(axis=0)) / sd, np.nan)
        frac = np.where(n_a[:, None] > 0, within / n_a[:, None], np.nan)
    def out(a, digits):
        return [[None if np.isnan(v) else round(float(v), digits) for v in row] for row in a]

    # Categorise the numbers as written, rounded as score_pairs rounds them, so
    # a category always agrees with the clq and z beside it.
    clq_out, z_out = out(clq, 4), out(z, 3)
    category = [[_call({"n_pairs_observed": int(edges[i, j]), "null_z": z_out[i][j], "clq": clq_out[i][j]}, prof)
                 for j in range(s)] for i in range(s)]
    return {"types": [{"type": t, "label": ds.name(t), "n_cells": int(n_a[i])} for i, t in enumerate(types)],
            "knn_k": k, "radius_um": prof.radius_um, "baseline": f"random shift ≤{prof.shift_um:g} µm",
            "clq": clq_out, "null_z": z_out, "n_pairs_observed": edges.astype(int).tolist(),
            "null_mean_pairs": out(null.mean(axis=0), 2), "frac_with_partner_within_r": out(frac, 5),
            "category": category}


def _call(ab: dict, prof: Profile) -> str:
    if ab["n_pairs_observed"] < prof.min_pairs or ab["null_z"] is None or ab["clq"] is None:
        return "not_assessable"
    z, clq = ab["null_z"], ab["clq"]
    if z >= prof.z_call and clq > 1:
        return "enriched" if clq >= prof.clq_effect else "weakly_enriched"
    if z <= -prof.z_call and clq < 1:
        return "depleted" if clq <= 1 / prof.clq_effect else "weakly_depleted"
    return "neutral"


def _add_q(rows: list[dict]) -> None:
    """Benjamini-Hochberg q-values over the pairs scored together (two-sided p from null_z)."""
    idx = [i for i, r in enumerate(rows) if r.get("null_z") is not None]
    if not idx:
        return
    p = [2 * norm.sf(abs(rows[i]["null_z"])) for i in idx]
    q = multipletests(p, method="fdr_bh")[1]
    for i, qi in zip(idx, q, strict=True):
        rows[i]["q_value"] = float(f"{qi:.3g}")
