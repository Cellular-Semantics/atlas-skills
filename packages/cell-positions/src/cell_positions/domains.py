"""Discrete cell-type domains: where a type's share of all cells has a sharp edge.

Ported from the thalamus report 4 analysis (``analyses/thalamus-colocation/
r4_discrete.py``). Three layers:

Core, from section coordinates and labels only (no atlas, no registration):

1. The type's share of all cells as a smooth surface, per section: both
   counted on a grid and smoothed with a Gaussian; share = type / all, where
   there is tissue (all-cell density at least ``tissue_frac`` of the
   section's median over occupied pixels).
2. The domain: tissue where the share is at least ``domain_frac`` of the
   median share at the type's own cells (pooled over sections). Connected
   patches holding fewer than the type's ``min_patch_cells`` are dropped:
   they are a scattered cell's own bump in the surface.
3. Every cell's signed distance from the domain edge (negative inside), and
   the type's share of all cells in distance bins, pooled over sections.

From these: the share of the type's cells inside its domain, the domain's
share of the tissue, the contrast (share inside over share beyond
``far_x`` spacings), and the class: discrete, graded or broad. Length scales
are multiples of the dataset's median nearest-neighbour distance between
cells (``spacing_um``), so a change of platform or cell density does not
change what the parameters mean. It does not make them independent of the
size of the structures: a domain much larger than the smoothing still has a
sharp edge, but lobes closer than a few smoothing widths merge.

A null: the same measures for cells drawn at random from the type's own
sections, as many per section as the type has, seeded from the type's
accession so a type's null does not depend on which other types were asked
for. A type whose contrast does not exceed the null's is broad, whatever the
thresholds say. A draw whose domain covers more than ``broad_min_tissue`` of
the tissue has no contrast worth comparing (there is little tissue left
beyond it) and is only counted; a draw with a smaller domain and no cells
beyond ``far_x`` has unbounded contrast, and then every type is broad.

Atlas layer (cells with CCF coordinates and a parcellation index): the type's
main structure, the domain's purity (domain cells painted in it) and the
structure's coverage (its cells inside the domain), overall and per patch.

Symmetry layer (``mirror="atlas"``): each patch is left, right or across the
midline by its cells' CCF medio-lateral position, and the type's layout
(midline, bilateral pair, unilateral, several patches) is the commonest
arrangement over sections that hold both hemispheres. Sections that do not
(a hemisection, as in Zhuang ABCA-1) are not judged, so a type is never
called unilateral because only one side was imaged. Broad types have no
layout. A pair's distance from the midline is reported, not judged: a
midline nucleus split by a ventricle or by registration (PVT in Yao, 120 to
160 µm either side) and a true pair of nearby nuclei (MH, 190 to 280 µm)
are too close to separate by a fixed distance.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import Iterable
from dataclasses import asdict, dataclass, fields, replace

import numpy as np
from scipy import ndimage
from scipy.spatial import cKDTree

from cell_positions.ccf import BOTH_MIN, MIDLINE_ML_UM, both_hemispheres

KINDS = ("discrete", "graded", "broad", "not_assessable")
LAYOUTS = ("midline", "bilateral_pair", "unilateral", "multi_patch")
#: The type-level layout: a section arrangement, or mixed when none holds in enough sections.
TYPE_LAYOUTS = (*LAYOUTS, "mixed")
MIRRORS = ("none", "atlas")

#: Fields that identify the data rather than the method.
DATA_FIELDS = ("dataset_id", "data_sha256", "level", "spacing_um")


@dataclass(frozen=True)
class DomainProfile:
    """Every parameter that changes a domain call, hashed into ``profile_id``.

    Length parameters ending ``_x`` are multiples of ``spacing_um``. The
    defaults reproduce report 4 on Yao 2023 (spacing 12.5 µm: a 10 µm grid,
    50 µm smoothing, 200 µm "far").
    """

    # --- the data -------------------------------------------------------------
    dataset_id: str
    data_sha256: str
    level: str
    #: Median distance from a cell to its nearest neighbour in the same section, µm.
    spacing_um: float

    # --- the share surface and the domain -------------------------------------
    grid_x: float = 0.8
    sigma_x: float = 4.0
    margin_x: float = 120.0
    tissue_frac: float = 0.05
    domain_frac: float = 0.5
    #: Sections with fewer of the type's cells are left out.
    min_section_cells: int = 10
    #: A patch needs this share of the type's median cells per section, clipped to [floor, cap].
    patch_share: float = 0.25
    patch_floor: int = 5
    patch_cap: int = 20
    #: Distance-bin edges from the domain edge, negative inside.
    edges_x: tuple[float, ...] = (-24, -16, -8, -4, -2, 0, 2, 4, 6, 8, 12, 16, 24, 32, 48, 80, 160)
    far_x: float = 16.0
    #: Share below this fraction of the inside share counts as the edge's drop.
    drop_fraction: float = 0.1

    # --- classification ---------------------------------------------------------
    #: Set by eye on report 4's 14 examples (Yao 2023); see the domain-calling report.
    discrete_contrast: float = 20.0
    discrete_in_domain: float = 0.6
    discrete_max_tissue: float = 0.1
    broad_contrast: float = 5.0
    broad_min_tissue: float = 0.25
    broad_in_domain: float = 0.3
    #: Random draws for the null; 0 turns it off.
    n_null: int = 5
    seed: int = 0

    # --- atlas and symmetry layers ----------------------------------------------
    region_level: str = "structure"
    mirror: str = "none"
    #: A patch is across the midline (M) when each side holds at least this share of its cells.
    midline_share: float = 0.25
    #: A section holds both hemispheres when each side has at least this share of its CCF cells.
    both_min: float = BOTH_MIN
    #: A layout is called when this share of the judged sections agree; otherwise mixed.
    layout_agree: float = 0.5
    #: Layout is judged only when at least this share of the sections with a domain hold both hemispheres.
    layout_min_judged: float = 0.5

    def __post_init__(self):
        if self.mirror not in MIRRORS:
            raise ValueError(f"mirror must be one of {MIRRORS}, not {self.mirror!r}")

    def as_dict(self) -> dict:
        d = asdict(self)
        return {k: list(v) if isinstance(v, tuple) else v for k, v in d.items()}

    @property
    def profile_id(self) -> str:
        canon = json.dumps(self.as_dict(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canon.encode()).hexdigest()[:12]

    @classmethod
    def from_dict(cls, d: dict) -> DomainProfile:
        known = {f.name for f in fields(cls)}
        unknown = set(d) - known - {"profile_id"}
        if unknown:
            raise ValueError(f"unknown domain profile fields {sorted(unknown)}")
        p = cls(**{k: tuple(v) if isinstance(v, list) else v for k, v in d.items() if k in known})
        if "profile_id" in d and d["profile_id"] != p.profile_id:
            raise ValueError(f"profile_id {d['profile_id']} does not match its parameters ({p.profile_id})")
        return p

    def with_overrides(self, **kw) -> DomainProfile:
        return replace(self, **kw)

    def um(self, x: float) -> float:
        return x * self.spacing_um

    def scale(self) -> dict:
        """The length parameters resolved to µm for this dataset."""
        return {"spacing_um": round(self.spacing_um, 2), "grid_um": round(self.um(self.grid_x), 2),
                "sigma_um": round(self.um(self.sigma_x), 2), "far_um": round(self.um(self.far_x), 1),
                "edges_um": [round(self.um(e), 1) for e in self.edges_x]}


def section_index(section: np.ndarray) -> dict[str, np.ndarray]:
    """Section id -> the indices of its cells, from one sort."""
    order = np.argsort(section, kind="stable")
    secs, starts = np.unique(section[order], return_index=True)
    return {s: order[a:b] for s, a, b in zip(secs, starts, [*starts[1:], len(order)], strict=True)}


def cell_spacing(xy: np.ndarray, sections: np.ndarray | dict[str, np.ndarray], max_sections: int = 12) -> float:
    """Median nearest-neighbour distance within sections (every k-th section, for speed).

    ``sections``: per-cell section ids, or a ``section_index`` already built.
    """
    index = sections if isinstance(sections, dict) else section_index(sections)
    secs = sorted(index)
    step = max(1, len(secs) // max_sections)
    d = []
    for s in secs[::step]:
        p = xy[index[s]]
        if len(p) < 2:
            continue
        dd, _ = cKDTree(p).query(p, k=2)
        d.append(dd[:, 1])
    if not d:
        raise ValueError("no section holds two cells: cannot measure cell spacing")
    return float(np.median(np.concatenate(d)))


class Section:
    """One section's grid, all-cell density and tissue mask, built once."""

    def __init__(self, xy: np.ndarray, prof: DomainProfile):
        self.grid = prof.um(prof.grid_x)
        self.sigma_px = prof.sigma_x / prof.grid_x
        margin = prof.um(prof.margin_x)
        self.lo = xy.min(axis=0) - margin
        hi = xy.max(axis=0) + margin
        self.shape = tuple(np.ceil((hi - self.lo) / self.grid).astype(int) + 1)
        self.pix = np.floor((xy - self.lo) / self.grid).astype(np.int64)
        self.all = self.smooth(np.ones(len(xy), dtype=bool))
        occ = self.all[self.all > 0]
        self.tissue = self.all >= prof.tissue_frac * np.median(occ) if len(occ) else self.all > 0

    def smooth(self, mask: np.ndarray) -> np.ndarray:
        img = np.zeros(self.shape, dtype=np.float32)
        np.add.at(img, (self.pix[mask, 0], self.pix[mask, 1]), 1.0)
        return ndimage.gaussian_filter(img, self.sigma_px)


@dataclass
class Cells:
    """What the domain calls read, per cell: everything but the type labels is optional."""

    native_um: np.ndarray
    section: np.ndarray
    #: Per cell, the atlas structure name, or "unassigned"; None without an atlas.
    structure: np.ndarray | None = None
    #: Per cell, CCF medio-lateral µm (NaN where not registered); None without CCF.
    ml_um: np.ndarray | None = None


class Measurer:
    """Builds every section once, then measures any number of types."""

    def __init__(self, cells: Cells, prof: DomainProfile, sec_index: dict[str, np.ndarray] | None = None):
        self.cells, self.prof = cells, prof
        self.sec_index = sec_index if sec_index is not None else section_index(cells.section)
        self.sections = {s: Section(cells.native_um[m], prof) for s, m in self.sec_index.items()}
        self.both_sides = {}
        if prof.mirror == "atlas" and cells.ml_um is not None:
            for s, m in self.sec_index.items():
                ml = cells.ml_um[m]
                ml = ml[np.isfinite(ml)]
                self.both_sides[s] = len(ml) > 0 and both_hemispheres(float(np.mean(ml < MIDLINE_ML_UM)),
                                                                      prof.both_min)

    def patch_min(self, per_section: np.ndarray) -> int:
        p = self.prof
        return int(np.clip(round(p.patch_share * float(np.median(per_section))), p.patch_floor, p.patch_cap))

    def measure(self, is_t: np.ndarray, with_layers: bool = True) -> dict | None:
        """The measures for the cells in ``is_t``; None when no section holds enough of them."""
        p, c = self.prof, self.cells
        secs, counts = np.unique(c.section[is_t], return_counts=True)
        keep = counts >= p.min_section_cells
        secs = secs[keep]
        if len(secs) == 0:
            return None
        pmin = self.patch_min(counts[keep])
        surf, at_cells = {}, []
        for s in secs:
            S, m = self.sections[s], self.sec_index[s]
            tt = is_t[m]
            share = np.where(S.tissue, S.smooth(tt) / np.maximum(S.all, 1e-9), 0.0)
            surf[s] = share
            px = S.pix[tt]
            at_cells.append(share[px[:, 0], px[:, 1]])
        ref = float(np.median(np.concatenate(at_cells)))
        edges = np.array([p.um(e) for e in p.edges_x])
        nb = len(edges) - 1
        n_t, n_all = np.zeros(nb + 2), np.zeros(nb + 2)
        inside_t = total_t = dom_px = tis_px = 0
        thick = 0.0
        n_comp, elong = [], []
        main = None
        if with_layers and c.structure is not None:
            names_t = c.structure[is_t]
            vals, cnt = np.unique(names_t[names_t != "unassigned"], return_counts=True)
            if len(vals):
                main = str(vals[np.argmax(cnt)])
        pur = [0, 0]
        cov = [0, 0]
        patches = []
        for s in secs:
            S, m = self.sections[s], self.sec_index[s]
            tt = is_t[m]
            dom = S.tissue & (surf[s] >= p.domain_frac * ref)
            lab = None
            if dom.any():
                lab, nc = ndimage.label(dom)
                px = S.pix[tt]
                per = np.bincount(lab[px[:, 0], px[:, 1]], minlength=nc + 1)
                kept = np.flatnonzero(per >= pmin)
                dom = np.isin(lab, kept[kept > 0])
            if dom.any():
                inner = ndimage.distance_transform_edt(dom) * S.grid
                outer = ndimage.distance_transform_edt(~dom) * S.grid
                d = np.where(dom, -inner, outer)
                lab, nc = ndimage.label(dom)
                n_comp.append(nc)
                thick = max(thick, 2 * float(inner.max()))
                # The largest patch's area over that of a disc as thick as it is: about 1
                # for a round nucleus, large for a sheet such as a cortical layer.
                sizes = np.bincount(lab.ravel())[1:]
                big = int(np.argmax(sizes)) + 1
                t_big = 2 * float(inner[lab == big].max())
                if t_big > 0:
                    elong.append(sizes[big - 1] * S.grid ** 2 / (np.pi * t_big ** 2 / 4))
            else:
                d = np.full(S.shape, np.inf, dtype=np.float32)
                lab, nc = None, 0
                n_comp.append(0)
            dom_px += int(dom.sum())
            tis_px += int(S.tissue.sum())
            dc = d[S.pix[:, 0], S.pix[:, 1]]
            b = np.digitize(dc, edges)
            n_t += np.bincount(b[tt], minlength=nb + 2)
            n_all += np.bincount(b, minlength=nb + 2)
            inside_t += int((dc[tt] <= 0).sum())
            total_t += int(tt.sum())
            if with_layers and main is not None:
                nm = c.structure[m]
                ins = dc <= 0
                pur[0] += int((ins & (nm == main)).sum())
                pur[1] += int(ins.sum())
                cov[0] += int((ins & (nm == main)).sum())
                cov[1] += int((nm == main).sum())
            if with_layers and lab is not None and nc:
                patches += self._patches(s, S, lab, nc, tt)
        with np.errstate(divide="ignore", invalid="ignore"):
            share_bin = np.where(n_all > 0, n_t / n_all, np.nan)
        k0 = int(np.searchsorted(edges, 0)) + 1
        inside_share = n_t[:k0].sum() / max(n_all[:k0].sum(), 1)
        far = np.r_[False, edges[:-1] >= p.um(p.far_x), True]
        far_share = n_t[far].sum() / max(n_all[far].sum(), 1)
        drop = None
        for k in range(k0, nb + 1):
            if np.isfinite(share_bin[k]) and share_bin[k] < p.drop_fraction * inside_share:
                drop = float(edges[k - 1])
                break
        out = {
            "n_cells": int(is_t.sum()), "n_sections": len(secs), "min_patch_cells": pmin,
            "share_at_cells": round(ref, 4), "frac_in_domain": round(inside_t / max(total_t, 1), 4),
            "domain_tissue_frac": round(dom_px / max(tis_px, 1), 4),
            "domain_mm2_per_section": round(dom_px * (p.um(p.grid_x) / 1000) ** 2 / len(secs), 4),
            "inside_share": round(float(inside_share), 4), "far_share": round(float(far_share), 5),
            "contrast": None if far_share == 0 else round(float(inside_share / far_share), 1),
            "contrast_unbounded": bool(far_share == 0 and inside_share > 0),
            "drop_um": None if drop is None else round(drop, 1),
            "thickness_um": round(thick, 0),
            "patches_per_section": round(float(np.mean(n_comp)), 2),
            "elongation": round(float(np.median(elong)), 2) if elong else None,
        }
        if with_layers:
            out["edge_profile"] = {"share": [None if not np.isfinite(v) else round(float(v), 5) for v in share_bin],
                                   "n_type": n_t.astype(int).tolist(), "n_all": n_all.astype(int).tolist()}
            out["_main"], out["_purity"], out["_coverage"] = main, pur, cov
            out["_patches"] = patches
        return out

    def _patches(self, s, S: Section, lab: np.ndarray, nc: int, tt: np.ndarray) -> list[dict]:
        """One record per kept patch in this section: its cells, structure and side."""
        c, p = self.cells, self.prof
        m = self.sec_index[s]
        where = lab[S.pix[:, 0], S.pix[:, 1]]
        out = []
        for k in range(1, nc + 1):
            in_k = where == k
            rec = {"section": s, "n_type": int((in_k & tt).sum())}
            if c.structure is not None:
                nm = c.structure[m][in_k]
                vals, cnt = np.unique(nm[nm != "unassigned"], return_counts=True)
                if len(vals):
                    j = int(np.argmax(cnt))
                    rec["structure"], rec["purity_num"], rec["purity_den"] = str(vals[j]), int(cnt[j]), int(in_k.sum())
            if self.both_sides.get(s):
                ml = c.ml_um[m][in_k & tt]
                ml = ml[np.isfinite(ml)]
                if len(ml):
                    left = float(np.mean(ml < MIDLINE_ML_UM))
                    rec["side"] = "M" if min(left, 1 - left) >= p.midline_share else ("L" if left > 0.5 else "R")
                    rec["ml_mean"] = float(ml.mean())
            out.append(rec)
        return out


def classify(r: dict, prof: DomainProfile) -> str:
    """discrete, graded or broad from the measures, the thresholds and the null."""
    contrast = float("inf") if r["contrast_unbounded"] else (r["contrast"] or 0.0)
    null = r.get("null")
    if null:
        null_max = float("inf") if null.get("n_unbounded") else null.get("contrast_max")
        if null_max is not None and contrast <= null_max:
            return "broad"
    if (contrast >= prof.discrete_contrast and r["frac_in_domain"] >= prof.discrete_in_domain
            and r["domain_tissue_frac"] <= prof.discrete_max_tissue):
        return "discrete"
    if (contrast < prof.broad_contrast or r["domain_tissue_frac"] > prof.broad_min_tissue
            or r["frac_in_domain"] < prof.broad_in_domain):
        return "broad"
    return "graded"


def _null(meas: Measurer, is_t: np.ndarray, rng: np.random.Generator) -> dict | None:
    """The measures for random cells, as many per section as the type has there."""
    p = meas.prof
    if p.n_null <= 0:
        return None
    c = meas.cells
    secs, counts = np.unique(c.section[is_t], return_counts=True)
    contrasts, fracs, tissues, unbounded, spread = [], [], [], 0, 0
    for _ in range(p.n_null):
        draw = np.zeros(len(is_t), dtype=bool)
        for s, n in zip(secs, counts, strict=True):
            draw[rng.choice(meas.sec_index[s], size=int(n), replace=False)] = True
        r = meas.measure(draw, with_layers=False)
        if r is None:
            continue
        fracs.append(r["frac_in_domain"])
        tissues.append(r["domain_tissue_frac"])
        if r["domain_tissue_frac"] > p.broad_min_tissue:
            spread += 1
            continue
        unbounded += r["contrast_unbounded"]
        contrasts.append(np.inf if r["contrast_unbounded"] else (r["contrast"] or 0.0))
    if not fracs:
        return None
    cmax = float(np.max(contrasts)) if contrasts else None
    cmed = float(np.median(contrasts)) if contrasts else None
    # Unbounded contrasts are counted, not written: JSON has no infinity.
    return {"n": len(fracs), "n_spread": spread, "n_unbounded": unbounded,
            "contrast_max": round(cmax, 1) if cmax is not None and np.isfinite(cmax) else None,
            "contrast_median": round(cmed, 1) if cmed is not None and np.isfinite(cmed) else None,
            "frac_in_domain_max": round(float(np.max(fracs)), 4),
            "domain_tissue_frac_median": round(float(np.median(tissues)), 4)}


def _atlas(r: dict) -> dict | None:
    main = r.pop("_main")
    pur, cov = r.pop("_purity"), r.pop("_coverage")
    patches = r["_patches"]
    if main is None:
        return None
    groups: dict[tuple, list[dict]] = {}
    for q in patches:
        if "structure" in q:
            groups.setdefault((q["structure"], q.get("side")), []).append(q)
    per = []
    for (st, side), qs in sorted(groups.items(), key=lambda kv: -sum(q["n_type"] for q in kv[1])):
        per.append({"structure": st, "side": side, "n_patches": len(qs), "n_cells": sum(q["n_type"] for q in qs),
                    "purity": round(sum(q["purity_num"] for q in qs) / max(sum(q["purity_den"] for q in qs), 1), 4)})
    return {"main_structure": main, "purity": None if not pur[1] else round(pur[0] / pur[1], 4),
            "coverage": None if not cov[1] else round(cov[0] / cov[1], 4), "patches": per}


def _section_layout(sides: list[str]) -> str:
    n = Counter(sides)
    if n == Counter({"M": 1}):
        return "midline"
    if n == Counter({"L": 1, "R": 1}):
        return "bilateral_pair"
    if len(sides) == 1:
        return "unilateral"
    return "multi_patch"


def _layout(r: dict, meas: Measurer) -> dict:
    """The symmetry layer for one type: its layout over sections that hold both hemispheres."""
    p = meas.prof
    if p.mirror == "none":
        return {"status": "not_requested"}
    if r["kind"] == "broad":
        return {"status": "not_assessable", "reason": "a broad type has no domain to lay out"}
    if meas.cells.ml_um is None:
        return {"status": "not_assessable", "reason": "no CCF medio-lateral coordinates"}
    by_sec: dict[str, list[dict]] = {}
    for q in r["_patches"]:
        by_sec.setdefault(q["section"], []).append(q)
    judged = {s: qs for s, qs in by_sec.items() if meas.both_sides.get(s) and all("side" in q for q in qs)}
    n_with_domain = len(by_sec)
    if not judged or len(judged) < p.layout_min_judged * n_with_domain:
        return {"status": "not_assessable",
                "reason": f"{len(judged)} of the {n_with_domain} sections with a domain hold both hemispheres",
                "n_sections_judged": len(judged), "n_sections_with_domain": n_with_domain}
    per = {s: _section_layout([q["side"] for q in qs]) for s, qs in judged.items()}
    counts = Counter(per.values())
    top, n_top = counts.most_common(1)[0]
    layout = top if n_top >= p.layout_agree * len(per) else "mixed"
    out = {"status": "assessed", "layout": layout, "n_sections_judged": len(judged),
           "n_sections_with_domain": n_with_domain,
           "section_layouts": {k: counts.get(k, 0) for k in LAYOUTS}}
    pairs = [qs for s, qs in judged.items() if per[s] == "bilateral_pair"]
    if pairs:
        out["pair_midline_distance_um"] = round(float(np.median(
            [abs(q["ml_mean"] - MIDLINE_ML_UM) for qs in pairs for q in qs])), 1)
    if layout == "bilateral_pair" and pairs:
        nl = sum(q["n_type"] for qs in pairs for q in qs if q["side"] == "L")
        nr = sum(q["n_type"] for qs in pairs for q in qs if q["side"] == "R")
        # How far the right patch's mirror image is from the left patch, medio-laterally.
        off = [abs((MIDLINE_ML_UM - next(q for q in qs if q["side"] == "L")["ml_mean"])
                   - (next(q for q in qs if q["side"] == "R")["ml_mean"] - MIDLINE_ML_UM)) for qs in pairs]
        out["left_right_ratio"] = None if nr == 0 else round(nl / nr, 3)
        out["mirror_offset_um"] = round(float(np.median(off)), 1)
    return out


def _seed(prof: DomainProfile, accession: str) -> list[int]:
    return [prof.seed, int.from_bytes(hashlib.sha256(accession.encode()).digest()[:8], "little")]


def call_domains(meas: Measurer, types: Iterable[tuple[str, np.ndarray]], names: dict[str, str] | None = None,
                 progress=None) -> list[dict]:
    """One row per type: ``types`` gives (accession, boolean mask of its cells) pairs.

    Pass a generator to hold one mask at a time: a mask is a byte per cell,
    and thousands of types' masks would outgrow everything else.
    """
    prof = meas.prof
    rows = []
    for t, is_t in types:
        label = (names or {}).get(t, t)
        r = meas.measure(is_t)
        if r is None:
            rows.append({"type": t, "label": label, "n_cells": int(is_t.sum()), "kind": "not_assessable",
                         "reason": f"no section holds {prof.min_section_cells} or more of its cells"})
            continue
        rng = np.random.default_rng(_seed(prof, t))
        r["null"] = _null(meas, is_t, rng)
        r["kind"] = classify(r, prof)
        r["atlas"] = _atlas(r)
        r["layout"] = _layout(r, meas)
        r.pop("_patches")
        rows.append({"type": t, "label": label, **r})
        if progress:
            progress(f"{label}: {r['kind']}")
    return rows
