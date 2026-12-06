"""CCF regions as targets, and a type's density by signed distance from one.

Regions are MBA terms. A term CCF2020 paints at some level (division,
structure, substructure) is the set of parcellation indices carrying it; an
unpainted term is the union of its painted descendants (the vendored
``data/mba_ccf_membership.csv``, from Brain_Cell_KG); a term with no painted
descendant cannot be a target, and saying so is the answer.

The distance profile: every cell's signed distance to the region's surface
(negative inside), from a Euclidean distance transform of the region mask on
the annotation volume, so distances are quantised to its voxels. Density in
each distance shell is the type's cells over the *sampled* volume of the
shell: voxels holding at least one cell of any type. Sections are ~200 µm
apart, so the whole brain volume would make every shell look emptier than it
is, and raw counts would grow with shell size. The cells outside the region
are then split into a registration tail (excess density decaying from the
boundary; its length is fitted), a flat background (the median density beyond
``background_min_um``), and secondary locations (far regions holding a
cluster well above background).
"""

from __future__ import annotations

from dataclasses import dataclass
from importlib import resources
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import ndimage
from scipy.optimize import curve_fit
from scipy.spatial import cKDTree

from cell_positions.ccf import AnnotationVolume
from cell_positions.profile import Profile

LEVELS = ("organ", "category", "division", "structure", "substructure")
#: "elsewhere" is not in the issue's list: a concentrated type whose cells are
#: mostly outside the target (asked about the wrong region) is neither confined
#: nor diffuse, and calling it diffuse would misreport the type.
VERDICTS = ("confined", "confined_with_registration_tail", "confined_with_noise", "multi_region",
            "elsewhere", "scattered", "diffuse", "not_assessable")


class RegionError(ValueError):
    """The region cannot be a target (unknown, or not represented in the CCF)."""


@dataclass
class CcfTerms:
    #: parcellation_index -> {level: (curie, acronym)}
    by_index: dict[int, dict[str, tuple[str, str]]]
    #: curie -> set of parcellation indices painted with it at any level
    painted: dict[str, set[int]]
    acronym_to_curie: dict[str, str]
    curie_to_acronym: dict[str, str]
    #: vendored rollup: curie -> (coverage, [painted descendant curies])
    rollup: dict[str, tuple[str, list[str]]]

    @classmethod
    def from_files(cls, membership_csv: Path, term_csv: Path) -> CcfTerms:
        m = pd.read_csv(membership_csv, usecols=["parcellation_index", "parcellation_term_label",
                                                 "parcellation_term_set_name"])
        t = pd.read_csv(term_csv, usecols=["label", "acronym", "identifier"])
        label = dict(zip(t["label"], zip(t["identifier"], t["acronym"], strict=True), strict=True))
        by_index: dict[int, dict[str, tuple[str, str]]] = {}
        painted: dict[str, set[int]] = {}
        cols = ["parcellation_index", "parcellation_term_label", "parcellation_term_set_name"]
        for idx, lab, level in m[cols].itertuples(index=False):
            curie, acr = label[lab]
            by_index.setdefault(int(idx), {})[level] = (curie, acr)
            painted.setdefault(curie, set()).add(int(idx))
        roll = pd.read_csv(resources.files("cell_positions").joinpath("data/mba_ccf_membership.csv"), dtype=str)
        rollup = {}
        for curie, _lvl, cov, desc in roll.fillna("").itertuples(index=False):
            rollup[curie] = (cov or ("painted" if _lvl else "none"), [d for d in desc.split("|") if d])
        return cls(by_index, painted, dict(zip(t["acronym"], t["identifier"], strict=True)),
                   dict(zip(t["identifier"], t["acronym"], strict=True)), rollup)

    def resolve(self, region: str) -> str:
        """A CURIE for a CURIE or an acronym."""
        if region.startswith("MBA:"):
            return region
        if region in self.acronym_to_curie:
            return self.acronym_to_curie[region]
        raise RegionError(f"{region!r} is neither an MBA CURIE nor a CCF acronym")

    def indices(self, region: str) -> tuple[set[int], str]:
        """``(parcellation indices, how)``; how is painted, rollup:complete or rollup:partial."""
        curie = self.resolve(region)
        if curie in self.painted:
            return self.painted[curie], "painted"
        cov, desc = self.rollup.get(curie, ("unknown", []))
        if cov in ("complete", "partial") and desc:
            out: set[int] = set()
            for d in desc:
                out |= self.painted.get(d, set())
            if out:
                return out, f"rollup:{cov}"
        if cov == "none":
            raise RegionError(f"{curie} is not represented in CCF2020: no painted descendant anywhere "
                              "in its subtree, so it has no territory to measure against")
        raise RegionError(f"{curie} is not a known MBA term in the CCF tables")

    def names_at(self, index: np.ndarray, level: str) -> np.ndarray:
        """Acronym at ``level`` per parcellation index; 'unassigned' for 0 or missing."""
        index = np.asarray(index, dtype=float)
        top = max(self.by_index) + 1
        lut = np.full(top + 1, "unassigned", dtype=object)
        for i, v in self.by_index.items():
            if level in v:
                lut[i] = v[level][1]
        ok = np.isfinite(index) & (index >= 0) & (index < top)
        pos = np.full(len(index), top, dtype=np.int64)  # lut[top] is "unassigned"
        pos[ok] = index[ok].astype(np.int64)
        return lut[pos]


def signed_distance(volume: AnnotationVolume, indices: set[int], max_um: float | None = None) -> np.ndarray:
    """µm to the region boundary for every voxel: negative inside, positive outside.

    The boundary lies half a voxel beyond the centre of the region's outermost
    voxels, so no voxel is at 0: the outermost voxels inside are at minus half a
    voxel, their neighbours outside at plus half a voxel.

    With ``max_um``, the transform runs only in the region's bounding box grown
    by that margin, and voxels outside the box get ``max_um`` + one voxel: they
    are further than any distance bin needs. Exact within the box, and an
    order of magnitude faster for most regions than the whole volume.
    """
    mask = np.isin(volume.labels, np.fromiter(indices, dtype=volume.labels.dtype))
    if not mask.any():
        raise RegionError("the region paints no voxel of this annotation volume")
    res = volume.resolution_um
    if max_um is None:
        box = tuple(slice(0, s) for s in mask.shape)
    else:
        pad = int(np.ceil(max_um / res)) + 1
        nz = np.nonzero(mask)
        box = tuple(slice(max(0, int(a.min()) - pad), min(s, int(a.max()) + pad + 1))
                    for a, s in zip(nz, mask.shape, strict=True))
    sub = mask[box]
    out = np.full(mask.shape, (max_um or 0.0) + res, dtype=np.float32)
    outside = ndimage.distance_transform_edt(~sub) * res
    inside = ndimage.distance_transform_edt(sub) * res
    out[box] = np.where(sub, -(inside - res / 2), outside - res / 2)
    if max_um is not None:
        # A voxel inside the box can be nearer the box edge than the region; any
        # distance beyond max_um is only ever "beyond the last bin".
        np.minimum(out, max_um + res, out=out)
    return out


def surface_distance(volume: AnnotationVolume, indices: set[int], voxels: np.ndarray) -> np.ndarray:
    """Signed µm from each of ``voxels`` (flat indices) to the region's boundary.

    The surface is the region's voxels with a neighbour outside it. Distance is
    to the nearest surface voxel centre (a k-d tree, as Brain_Cell_KG's
    location templates do), moved half a voxel outward so that it is measured
    to the boundary between voxels: a surface voxel is then half a voxel inside
    (negative), never 0, and so is binned and counted as inside like the cells
    in it. It differs from ``signed_distance`` by under one voxel, and only the
    sampled voxels are ever queried, so it costs a fraction of a second per region.
    """
    mask = np.isin(volume.labels, np.fromiter(indices, dtype=volume.labels.dtype))
    nz = np.nonzero(mask)
    if len(nz[0]) == 0:
        raise RegionError("the region paints no voxel of this annotation volume")
    box = tuple(slice(max(0, int(a.min()) - 1), min(s, int(a.max()) + 2)) for a, s in zip(nz, mask.shape, strict=True))
    sub = mask[box]
    surface = sub & ~ndimage.binary_erosion(sub)
    offset = np.array([s.start for s in box])
    surf_um = (np.argwhere(surface) + offset) * volume.resolution_um
    pts = np.column_stack(np.unravel_index(voxels, volume.shape)) * volume.resolution_um
    d, _ = cKDTree(surf_um).query(pts)
    inside = mask.ravel()[voxels]
    half = volume.resolution_um / 2
    return np.where(inside, -(d + half), d - half).astype(np.float32)


def _exp(d, a, lam):
    return a * np.exp(-d / lam)


class RegionContext:
    """What every profile in one dataset shares: each cell's voxel, the sampled
    voxels and their regions, and per target region, the distance bins. Built
    once; a profile per type is then a few masked bincounts."""

    def __init__(self, cell_ccf: np.ndarray, all_region_names: np.ndarray, volume: AnnotationVolume,
                 terms: CcfTerms, prof: Profile):
        idx, self.ok = volume.voxel_index(cell_ccf)
        flat = np.ravel_multi_index(idx[self.ok].T, volume.shape)
        self.sampled, self.inv = np.unique(flat, return_inverse=True)
        self.names = all_region_names[self.ok]
        self.vox_region = terms.names_at(volume.labels.ravel()[self.sampled].astype(float), prof.region_level)
        self.vox_mm3 = (volume.resolution_um / 1000.0) ** 3
        self.prof = prof
        edges = np.asarray(prof.bin_edges_um, dtype=float)
        self.edges = np.r_[-np.inf, edges, np.inf]
        self._regions: dict[str, tuple] = {}

    def region(self, key: str, d_vox: np.ndarray) -> tuple:
        """``d_vox``: signed distance of each sampled voxel (``surface_distance(..., ctx.sampled)``)."""
        if key not in self._regions:
            d_all = d_vox[self.inv]
            nb = len(self.edges) - 1
            b_vox = np.digitize(d_vox, self.edges) - 1
            b_all = np.digitize(d_all, self.edges) - 1
            self._regions = {key: (d_vox, d_all, b_all, np.bincount(b_vox, minlength=nb),
                                   np.bincount(b_all, minlength=nb))}  # one region at a time
        return self._regions[key]


def distance_profile(ctx: RegionContext, region_key: str, d_vox: np.ndarray, is_type: np.ndarray,
                     confidence: np.ndarray | None = None) -> dict:
    """The profile and decomposition for one type against one region.

    ``is_type`` and ``confidence`` cover every CCF-registered cell (all types),
    in the order ``ctx`` was built with.
    """
    prof = ctx.prof
    t_ok = is_type[ctx.ok]
    n_total = int(t_ok.sum())
    out = {"n_total": n_total}
    if n_total < prof.region_min_cells:
        return {**out, "verdict": "not_assessable",
                "reason": f"{n_total} cells, below the minimum of {prof.region_min_cells}"}

    d_vox, d_all, b_all, n_vox, n_c = ctx.region(region_key, d_vox)
    sampled, vox_mm3, edges = ctx.sampled, ctx.vox_mm3, ctx.edges
    d_t = d_all[t_ok]
    nb = len(edges) - 1
    n_t = np.bincount(b_all[t_ok], minlength=nb)
    with np.errstate(divide="ignore", invalid="ignore"):
        density = np.where(n_vox > 0, n_t / (n_vox * vox_mm3), np.nan)
        share = np.where(n_c > 0, n_t / n_c, np.nan)
    lo, hi = edges[:-1], edges[1:]
    mid = np.where(np.isfinite(lo) & np.isfinite(hi), (lo + hi) / 2, np.where(np.isfinite(lo), lo, hi))

    inside = d_t <= 0
    n_inside = int(inside.sum())
    far_bins = (lo >= prof.background_min_um) & (n_vox > 0)
    bg = float(np.nanmedian(density[far_bins])) if far_bins.any() else 0.0

    # Registration tail: excess over background in the shells just outside.
    near = (lo >= 0) & (hi <= prof.tail_max_um) & (n_vox > 0)
    excess_cells = np.clip(n_t - bg * n_vox * vox_mm3, 0, None)
    n_tail = round(float(excess_cells[near].sum()))
    tail_decay = None
    if near.sum() >= 3 and excess_cells[near].sum() > 0:
        x = mid[near]
        y = (density - bg)[near]
        try:
            (_amp, lam), _ = curve_fit(_exp, x, np.clip(y, 0, None), p0=(max(y.max(), 1e-6), 100.0),
                                    bounds=([0, 5.0], [np.inf, 5000.0]), maxfev=5000)
            # At a bound the excess does not decay over the window: no tail length to report.
            tail_decay = round(float(lam), 1) if 5.0 < lam < 0.99 * 5000.0 else None
        except (RuntimeError, ValueError):
            tail_decay = None

    # Secondary locations: far cells clustered in another region above background.
    far_cell = d_t > prof.tail_max_um
    names_t = ctx.names[t_ok]
    secondary = []
    n_secondary = 0
    if far_cell.any():
        far_vox = d_vox > prof.tail_max_um
        reg_vol = pd.Series(ctx.vox_region[far_vox]).value_counts() * vox_mm3
        reg_n = pd.Series(names_t[far_cell]).value_counts()
        for region, n in reg_n.items():
            if region == "unassigned" or n < prof.secondary_min_cells:
                continue
            vol = float(reg_vol.get(region, 0.0))
            dens = n / vol if vol > 0 else np.inf
            if bg == 0 or dens >= prof.secondary_fold * bg:
                excess = round(float(n - bg * vol))
                if excess >= prof.secondary_min_cells:
                    secondary.append({"region": str(region), "n_cells": int(n), "excess_cells": excess,
                                      "fraction_of_type": round(n / n_total, 4),
                                      "density_fold_over_background": None if bg == 0 else round(dens / bg, 2)})
                    n_secondary += excess
    secondary.sort(key=lambda r: -r["excess_cells"])
    n_outside = n_total - n_inside
    n_background = max(0, n_outside - n_tail - n_secondary)

    overall_density = n_total / (len(sampled) * vox_mm3)
    inside_vox = n_vox[hi <= 0].sum()
    inside_density = n_inside / (inside_vox * vox_mm3) if inside_vox else 0.0
    enrichment = inside_density / overall_density if overall_density else 0.0
    # Whether the type is concentrated anywhere: its density in its own main
    # region over its overall density. Diffuse is a property of the type, not
    # of the target; a concentrated type mostly outside the target is "elsewhere".
    home = main_region(names_t)
    home_enrichment = 0.0
    if home is not None:
        home_vol = float((ctx.vox_region == home).sum()) * vox_mm3
        if home_vol > 0 and overall_density:
            home_enrichment = (int((names_t == home).sum()) / home_vol) / overall_density

    n_home_outside = int(((names_t == home) & ~inside).sum()) if home is not None else 0
    verdict = region_verdict(n_total, n_inside, n_tail, n_background, n_secondary, n_home_outside,
                             enrichment, home_enrichment, prof)

    res = {**out, "n_inside": n_inside, "fraction_inside": round(n_inside / n_total, 4),
           "n_registration_tail": n_tail, "n_background": n_background, "n_secondary": n_secondary,
           "tail_decay_um": tail_decay, "background_density_per_mm3": round(bg, 3),
           "inside_enrichment": round(float(enrichment), 3),
           "main_region": home, "main_region_enrichment": round(float(home_enrichment), 3),
           "secondary_regions": secondary[:10], "verdict": verdict,
           "density_profile": [
               {"from_um": None if not np.isfinite(a) else float(a), "to_um": None if not np.isfinite(b) else float(b),
                "n_cells": int(c), "n_sampled_voxels": int(v),
                "density_per_mm3": None if not np.isfinite(dn) else round(float(dn), 3),
                "share_of_all_cells": None if not np.isfinite(s) else round(float(s), 5)}
               for a, b, c, v, dn, s in zip(lo, hi, n_t, n_vox, density, share, strict=True)]}
    if confidence is not None:
        conf_t = confidence[ctx.ok][t_ok]
        if np.isfinite(conf_t).any():
            res["confidence_inside_median"] = _med(conf_t[inside])
            res["confidence_far_median"] = _med(conf_t[far_cell])
    return res


def region_verdict(n_total: int, n_inside: int, n_tail: int, n_background: int, n_secondary: int,
                   n_home_outside: int, enrichment: float, home_enrichment: float, prof: Profile) -> str:
    """The verdict from a profile's decomposition.

    Dense inside the target is not enough for "confined": a small type with a
    few cells in a small region is dense there even when most of it is
    somewhere else. Confined needs ``confined_min_share`` of the type inside or
    in the tail. Short of that, the type is multi_region when secondary sites
    hold enough of it, elsewhere when its own main region outside the target
    holds more cells than the target does, and otherwise scattered: no place,
    the target included, holds most of it.
    """
    share_min = max(prof.secondary_min_cells, prof.component_share * n_total)
    if home_enrichment < prof.region_diffuse_fold:
        return "diffuse"
    if enrichment < prof.region_diffuse_fold:
        return "elsewhere"
    if n_secondary >= share_min:
        return "multi_region"
    if n_inside + n_tail < prof.confined_min_share * n_total:
        return "elsewhere" if n_home_outside > n_inside else "scattered"
    if max(n_tail, n_background) >= prof.component_share * n_total:
        return "confined_with_registration_tail" if n_tail >= n_background else "confined_with_noise"
    return "confined"


def _med(v):
    v = v[np.isfinite(v)]
    return round(float(np.median(v)), 4) if len(v) else None


def main_region(region_names: np.ndarray) -> str | None:
    """The region holding most of a type's cells, ignoring unassigned."""
    s = pd.Series(region_names)
    s = s[s != "unassigned"]
    return None if s.empty else str(s.value_counts().index[0])
