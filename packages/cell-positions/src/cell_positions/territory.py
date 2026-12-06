"""Layer 1: where types sit in CCF space, at territory scale (≥ 50 µm).

For each type at each rung of a grid ladder:

- occupancy: its cells counted per voxel (grid anchored at the CCF origin, so
  every dataset shares it), normalised to a distribution;
- territory: the smallest set of voxels holding ``territory_fraction`` of its
  cells (most populous voxels first);
- ceilings, from repeated random split-halves: ``ceil_overlap`` is the mean
  Bhattacharyya coefficient between the halves, ``ceil_contain`` the mean
  share of one half inside the other half's territory. They are what a pair
  scores when the two "types" are the same population sampled twice;
- floor: the share of *all* cells (every type) inside the territory, which is
  what a type spread like the tissue itself would score.

A type's reliable rung is the finest at which its *own* halves overlap at least
``reliable_self_bc``. A pair is scored at the coarser of its two types' rungs,
and its containments are normalised between floor and ceiling. Types with too
few cells for stable ceilings take their parent type's for normalisation only
(more cells, so a higher ceiling, so a lower normalised score: conservative),
flagged; the parent never makes a type reliable at a finer rung.

The ceilings come from half-size samples, so a full-size pair can exceed them:
normalised values above 1 mean "as close as two resamples, or closer", as with
``BC_norm`` above 1 in the reference write-up. They are not clipped.

Diffuse: a territory covering more than ``diffuse_territory_share`` of the
sampled voxels at the coarsest rung (microglia, astrocytes). Its pairs are
reported but not categorised.
"""

from __future__ import annotations

import numpy as np
from scipy import sparse
from statsmodels.stats.proportion import proportion_confint

from cell_positions.colocation import bhattacharyya, split_half
from cell_positions.dataset import Dataset, parent_level
from cell_positions.profile import Profile

#: CCF extent (AP, DV, ML) in µm: 25 µm volume shape 528 x 320 x 456.
CCF_EXTENT_UM = np.array([13200.0, 8000.0, 11400.0])

CATEGORIES = ("a⊂b", "b⊂a", "≈", "partial", "disjoint", "diffuse", "not_assessable")


class Grid:
    """Cells binned into voxels of one size; only voxels holding a cell are kept as columns."""

    def __init__(self, coords_um: np.ndarray, voxel_um: float):
        shape = tuple(int(s) for s in np.ceil(CCF_EXTENT_UM / voxel_um))
        idx = np.clip(np.floor(coords_um / voxel_um).astype(np.int64), 0, np.array(shape) - 1)
        flat = np.ravel_multi_index(idx.T, shape)
        self.voxel_um = voxel_um
        self.voxels, self.col = np.unique(flat, return_inverse=True)
        self.n_cols = len(self.voxels)
        self.all_counts = np.bincount(self.col, minlength=self.n_cols).astype(np.float64)

    def counts(self, rows: np.ndarray, n_rows: int, mask: np.ndarray | None = None) -> sparse.csr_matrix:
        """Type x voxel counts. ``rows`` is each cell's type row; ``mask`` selects cells."""
        r, c = (rows, self.col) if mask is None else (rows[mask], self.col[mask])
        m = sparse.csr_matrix((np.ones(len(r)), (r, c)), shape=(n_rows, self.n_cols))
        m.sum_duplicates()
        return m


def territory(row: sparse.csr_matrix, fraction: float) -> np.ndarray:
    """Columns of the smallest voxel set holding ``fraction`` of the row's cells."""
    data, cols = row.data, row.indices
    if data.sum() == 0:
        return np.empty(0, dtype=np.int64)
    order = np.argsort(-data, kind="stable")
    cum = np.cumsum(data[order])
    k = int(np.searchsorted(cum, fraction * cum[-1] - 1e-9)) + 1
    return cols[order[:k]]


def _row_bc(a: sparse.csr_matrix, b: sparse.csr_matrix) -> np.ndarray:
    """Per-row Bhattacharyya coefficient between matching rows of two count matrices."""
    def sqrt_dist(m):
        s = np.asarray(m.sum(axis=1)).ravel()
        s[s == 0] = 1
        p = sparse.diags(1.0 / s) @ m
        p = p.tocsr()
        p.data = np.sqrt(p.data)
        return p
    return np.asarray(sqrt_dist(a).multiply(sqrt_dist(b)).sum(axis=1)).ravel()


def _halves(rows: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    """True for the cells in half A, a random half of each type."""
    order = rng.permutation(len(rows))
    srt = order[np.argsort(rows[order], kind="stable")]
    rank = np.empty(len(rows), dtype=np.int64)
    # Rank within type, in random order: even ranks are half A.
    starts = np.r_[0, np.flatnonzero(np.diff(rows[srt])) + 1]
    run = np.arange(len(srt)) - np.repeat(starts, np.diff(np.r_[starts, len(srt)]))
    rank[srt] = run
    return rank % 2 == 0


def _type_stats(grid: Grid, rows: np.ndarray, n_types: int, prof: Profile, rng) -> dict[str, np.ndarray]:
    full = grid.counts(rows, n_types)
    n = np.asarray(full.sum(axis=1)).ravel()
    share = np.zeros(n_types)
    floor = np.zeros(n_types)
    total = grid.all_counts.sum()
    for t in range(n_types):
        terr = territory(full.getrow(t), prof.territory_fraction)
        share[t] = len(terr) / grid.n_cols
        floor[t] = grid.all_counts[terr].sum() / total
    self_bc = np.zeros(n_types)
    self_contain = np.zeros(n_types)
    for _ in range(prof.ceiling_splits):
        a_mask = _halves(rows, rng)
        ha, hb = grid.counts(rows, n_types, a_mask), grid.counts(rows, n_types, ~a_mask)
        self_bc += _row_bc(ha, hb)
        for t in range(n_types):
            ra, rb = ha.getrow(t), hb.getrow(t)
            na, nb = ra.data.sum(), rb.data.sum()
            if na == 0 or nb == 0:
                continue
            ta, tb = territory(ra, prof.territory_fraction), territory(rb, prof.territory_fraction)
            ca = ra.toarray().ravel()[tb].sum() / na
            cb = rb.toarray().ravel()[ta].sum() / nb
            self_contain[t] += (ca + cb) / 2
    return {"n_cells": n, "territory_share": share, "floor": floor,
            "ceil_overlap": self_bc / prof.ceiling_splits, "ceil_contain": self_contain / prof.ceiling_splits}


def calibrate(ds: Dataset, prof: Profile, progress=None) -> dict:
    """Per-type ceilings, floors, territories and reliable rung, at every rung of the ladder."""
    if ds.ccf_um is None or not ds.has_ccf.any():
        raise ValueError(f"{ds.dataset_id} has no CCF coordinates: Layer 1 needs them")
    coords = ds.ccf_um[ds.has_ccf]
    types = ds.types[ds.has_ccf].astype(str)
    names, rows = np.unique(types, return_inverse=True)
    counts = np.bincount(rows, minlength=len(names))
    plevel = parent_level(ds.taxonomy, prof.level)
    parents = np.array([ds.taxonomy.ancestor(t, plevel) if plevel else None for t in names], dtype=object)
    small = counts < prof.ceiling_min_cells
    need_parent = sorted({p for p, s in zip(parents, small, strict=True) if s and p})
    parent_rows = None
    if need_parent:
        up = {t: ds.taxonomy.ancestor(t, plevel) for t in names}
        cell_parent = np.array([up[t] for t in types], dtype=object)
        keep = np.isin(cell_parent, need_parent)
        p_names, p_rows = np.unique(cell_parent[keep].astype(str), return_inverse=True)
        parent_rows = (keep, p_names, p_rows)

    rng = np.random.default_rng(prof.seed)
    per_rung = {}
    for vox in prof.ladder_um:
        if progress:
            progress(f"rung {vox:g} µm")
        grid = Grid(coords, vox)
        stats = _type_stats(grid, rows, len(names), prof, rng)
        # The type's own split-half overlap decides its reliable rung, whatever
        # its size: reliability is about this type's sampling noise. A parent's
        # ceiling only stands in for normalisation (below), never for this.
        stats["self_overlap"] = stats["ceil_overlap"].copy()
        if parent_rows is not None:
            keep, p_names, p_rows = parent_rows
            pgrid = grid  # same voxels; only the cells differ
            pstats = _type_stats_subset(pgrid, keep, p_rows, len(p_names), prof, rng)
            pidx = {n: i for i, n in enumerate(p_names)}
            for t in np.flatnonzero(small):
                p = parents[t]
                if p in pidx:
                    for key in ("ceil_overlap", "ceil_contain"):
                        stats[key][t] = pstats[key][pidx[p]]
                else:
                    stats["ceil_overlap"][t] = np.nan
                    stats["ceil_contain"][t] = np.nan
        # Top-1 split-half recovery over types with >= 200 cells, the threshold
        # of `cell-positions qc` and the Brain_Cell_KG reference run. Coordinates
        # are clipped into the CCF box as Grid does: a cell a few µm below 0
        # would otherwise get a negative voxel index.
        _, summary = split_half(np.clip(coords, 0, CCF_EXTENT_UM - 1e-6), types, voxel_um=vox,
                                seed=prof.seed, origin=np.zeros(3))
        stats["top1_recovery"] = summary.get("top1_recovery")
        stats["n_sampled_voxels"] = grid.n_cols
        per_rung[vox] = stats

    out_types = []
    for t, name in enumerate(names):
        rungs = {}
        reliable = None
        for vox in prof.ladder_um:
            s = per_rung[vox]
            rec = {k: _num(s[k][t]) for k in ("territory_share", "floor", "self_overlap", "ceil_overlap", "ceil_contain")}
            rungs[f"{vox:g}"] = rec
            if reliable is None and rec["self_overlap"] is not None and rec["self_overlap"] >= prof.reliable_self_bc:
                reliable = vox
        coarsest = rungs[f"{prof.ladder_um[-1]:g}"]
        diffuse = bool(coarsest["territory_share"] is not None
                       and coarsest["territory_share"] > prof.diffuse_territory_share)
        source = "own" if not small[t] else ("parent" if parents[t] and coarsest["ceil_overlap"] is not None else "none")
        out_types.append({
            "accession": name, "name": ds.name(name), "n_cells": int(counts[t]),
            "parent": parents[t], "ceiling_source": source,
            "reliable_um": reliable, "diffuse": diffuse, "rungs": rungs,
        })
    return {
        "kind": "cell-positions calibration",
        "profile": prof.as_dict(), "profile_id": prof.profile_id,
        "dataset_id": ds.dataset_id, "level": prof.level, "parent_level": plevel,
        "n_cells_ccf": len(coords),
        "rungs": {f"{v:g}": {"n_sampled_voxels": per_rung[v]["n_sampled_voxels"],
                             "top1_recovery": per_rung[v]["top1_recovery"]}
                  for v in prof.ladder_um},
        "types": out_types,
    }


def _type_stats_subset(grid: Grid, keep: np.ndarray, rows_sub: np.ndarray, n: int, prof: Profile, rng):
    """Ceilings for a subset of the grid's cells (parent types), on the same voxels."""
    sub = Grid.__new__(Grid)
    sub.voxel_um, sub.voxels, sub.n_cols = grid.voxel_um, grid.voxels, grid.n_cols
    sub.col = grid.col[keep]
    sub.all_counts = grid.all_counts
    return _type_stats(sub, rows_sub, n, prof, rng)


def _num(v):
    v = float(v)
    return None if not np.isfinite(v) else round(v, 5)


# --- pair scoring -------------------------------------------------------------------------


def _ci(k: int, n: int, alpha: float) -> list[float]:
    lo, hi = proportion_confint(k, n, alpha=alpha, method="wilson")
    return [round(float(lo), 5), round(float(hi), 5)]


def _norm(c, floor, ceil):
    if c is None or floor is None or ceil is None or ceil - floor <= 1e-9:
        return None
    return round(float((c - floor) / (ceil - floor)), 4)


def categorise(norm_ab, norm_ba, prof: Profile) -> str:
    if norm_ab is None or norm_ba is None:
        return "not_assessable"
    hi, lo = prof.contain_high, prof.contain_low
    if norm_ab >= hi and norm_ba >= hi:
        return "≈"
    if norm_ab >= hi:
        return "a⊂b"
    if norm_ba >= hi:
        return "b⊂a"
    if max(norm_ab, norm_ba) >= lo:
        return "partial"
    return "disjoint"


class Scorer:
    """Pairs scored against one calibration, on the same data and profile."""

    def __init__(self, ds: Dataset, prof: Profile, calibration: dict, region_names: np.ndarray | None = None):
        if calibration["profile_id"] != prof.profile_id:
            from cell_positions.profile import require_same
            require_same(calibration["profile_id"], prof.profile_id, "calibration")
        self.ds, self.prof, self.cal = ds, prof, calibration
        self.by_acc = {t["accession"]: t for t in calibration["types"]}
        self.coords = ds.ccf_um[ds.has_ccf]
        types = ds.types[ds.has_ccf].astype(str)
        # Each type's cells, found once: scoring one type against every other
        # would otherwise compare every cell's label four times per pair.
        order = np.argsort(types, kind="stable")
        names, starts = np.unique(types[order], return_index=True)
        self._cells = dict(zip(names, np.split(order, starts[1:]), strict=True))
        self.regions = None
        if region_names is not None:
            self.region_names, self.regions = np.unique(region_names[ds.has_ccf].astype(str), return_inverse=True)
        self._grids: dict[float, Grid] = {}

    def grid(self, vox: float) -> Grid:
        if vox not in self._grids:
            self._grids[vox] = Grid(self.coords, vox)
        return self._grids[vox]

    def cells(self, acc: str) -> np.ndarray:
        """Positions of the type's cells among the CCF-registered cells."""
        return self._cells.get(acc, np.empty(0, dtype=np.int64))

    def _row(self, grid: Grid, acc: str) -> sparse.csr_matrix:
        cols, n = np.unique(grid.col[self.cells(acc)], return_counts=True)
        return sparse.csr_matrix((n.astype(np.float64), (np.zeros(len(cols), dtype=np.int64), cols)),
                                 shape=(1, grid.n_cols))

    def score(self, a: str, b: str) -> dict:
        prof = self.prof
        ta, tb = self.by_acc.get(a), self.by_acc.get(b)
        base = {"type_a": a, "type_b": b, "label_a": self.ds.name(a), "label_b": self.ds.name(b),
                "profile_id": prof.profile_id, "dataset_id": self.ds.dataset_id, "level": prof.level,
                "layer": 1}
        if ta is None or tb is None:
            missing = [x for x, t in ((a, ta), (b, tb)) if t is None]
            return {**base, "category": "not_assessable", "scale_um": None,
                    "reason": f"no CCF cells of {missing} at level {prof.level}"}
        rungs = [t["reliable_um"] for t in (ta, tb)]
        if None in rungs:
            return {**base, "category": "not_assessable", "scale_um": None, "n_a": ta["n_cells"], "n_b": tb["n_cells"],
                    "reason": "no rung of the ladder is reliable for " +
                              ", ".join(t["accession"] for t in (ta, tb) if t["reliable_um"] is None)}
        scale = max(rungs)
        grid = self.grid(scale)
        ra, rb = self._row(grid, a), self._row(grid, b)
        na, nb = int(ra.data.sum()), int(rb.data.sum())
        terr_a = territory(ra, prof.territory_fraction)
        terr_b = territory(rb, prof.territory_fraction)
        k_ab = int(ra.data[np.isin(ra.indices, terr_b)].sum())
        k_ba = int(rb.data[np.isin(rb.indices, terr_a)].sum())
        p = sparse.vstack([ra, rb]).tocsr()
        s = np.asarray(p.sum(axis=1)).ravel()
        bc = float(bhattacharyya(sparse.diags(1.0 / s) @ p)[0, 1])
        ka, kb = f"{scale:g}", f"{scale:g}"
        ceil_a, ceil_b = ta["rungs"][ka]["ceil_overlap"], tb["rungs"][kb]["ceil_overlap"]
        cc_a, cc_b = ta["rungs"][ka]["ceil_contain"], tb["rungs"][kb]["ceil_contain"]
        fl_a, fl_b = ta["rungs"][ka]["floor"], tb["rungs"][kb]["floor"]
        c_ab, c_ba = k_ab / na, k_ba / nb
        norm_ab, norm_ba = _norm(c_ab, fl_b, cc_b), _norm(c_ba, fl_a, cc_a)
        ceil = max(x for x in (ceil_a, ceil_b) if x is not None) if (ceil_a or ceil_b) else None
        if ta["diffuse"] or tb["diffuse"]:
            category = "diffuse"
        else:
            category = categorise(norm_ab, norm_ba, prof)
        row = {**base, "scale_um": scale, "n_a": na, "n_b": nb,
               "bhattacharyya": round(bc, 5), "BC_norm": round(bc / ceil, 4) if ceil else None,
               "ceil_a": ceil_a, "ceil_b": ceil_b,
               "contain_a_in_b": round(c_ab, 5), "contain_a_in_b_ci": _ci(k_ab, na, prof.ci_alpha),
               "contain_b_in_a": round(c_ba, 5), "contain_b_in_a_ci": _ci(k_ba, nb, prof.ci_alpha),
               "contain_floor_a": fl_a, "contain_floor_b": fl_b,
               "contain_ceil_a": cc_a, "contain_ceil_b": cc_b,
               "norm_contain_a_in_b": norm_ab, "norm_contain_b_in_a": norm_ba,
               "diffuse_a": ta["diffuse"], "diffuse_b": tb["diffuse"],
               "ceiling_source_a": ta["ceiling_source"], "ceiling_source_b": tb["ceiling_source"],
               "category": category}
        if self.regions is not None:
            row["top_shared_regions"] = self.shared_regions(a, b)
        return row

    def shared_regions(self, a: str, b: str, top: int = 3) -> list[dict]:
        n = len(self.region_names)
        fa, fb = (np.bincount(self.regions[self.cells(t)], minlength=n) for t in (a, b))
        fa, fb = fa / max(fa.sum(), 1), fb / max(fb.sum(), 1)
        shared = np.minimum(fa, fb)
        # Ties in shared share go to the region named first, so the order is reproducible.
        best = np.lexsort((self.region_names, -shared))[:top]
        return [{"region": str(self.region_names[i]), "fraction_a": round(float(fa[i]), 4),
                 "fraction_b": round(float(fb[i]), 4), "shared": round(float(shared[i]), 4)}
                for i in best if shared[i] > 0]
