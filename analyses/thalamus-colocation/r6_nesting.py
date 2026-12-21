"""Report 6: do the discrete thalamic domains nest, or do they partly overlap?

    packages/cell-positions/.venv/bin/python analyses/thalamus-colocation/r6_nesting.py

If discrete domains mark nuclei and sub-nuclear zones, any two of them should
be disjoint (at most meeting along an edge) or nested; a partial overlap is
not consistent with their edges being the edges of nuclei. Everything is in
each section's own coordinates, as in report 4, so CCF registration plays no
part; the CCF parcels are not used.

Units, chosen top-down so that no taxonomy level is fixed in advance. Over the
neuronal clusters in report 1's thalamic census:

- A supertype above them is a unit when it is discrete (report 4's test) and
  single: in at least SINGLE_SHARE of its sections (by its cells) no side has
  more than one domain component. A component's side is L, R, or M (across the
  midline, counting on both sides), from its own cells' CCF ML.
- Its discrete, single clusters are units too, a second tier inside it.
- Under a supertype that is not, each cluster is judged the same way.
- Discrete clusters with several components on a side are noted and left out
  for now; graded and broad ones are listed.

Relations, per section, between the components of two units' domains. Two
domains that meet overlap in a band about the smoothing's width, so an
overlap counts only where it is thicker than BAND_UM (2 sigma): thickness is
twice the deepest point inside it.

- abut: no overlap, or only a thin band.
- nested: the smaller's part outside the larger is no thicker than the band.
- same: each one's part outside the other is no thicker than the band.
- partial: anything else.

A pair's relation is the commonest over its sections, with the share that
agree. Domains are also redrawn at the other DOMAIN_FRACS, units fixed, to
see whether the partial calls depend on where the domain edge is drawn.
Writes results/r6_nesting.json.
"""

from __future__ import annotations

import dataclasses
import sys
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path

import numpy as np
from scipy import ndimage

sys.path.insert(0, str(Path(__file__).parent))
from common import is_neuronal, load, profile, read, write
from r4_discrete import (
    DATASET,
    GRID_UM,
    MIN_SECTION_CELLS,
    SIGMA_UM,
    Section,
    classify,
    patch_min,
    type_profile,
)

from cell_positions import scoring
from cell_positions.ccf import MIDLINE_ML_UM

BAND_UM = 2 * SIGMA_UM
SINGLE_SHARE = 0.8
MIDLINE_SHARE = 0.25
#: Report 4's domain threshold first; the others redraw the same units' domains.
DOMAIN_FRACS = (0.5, 0.35, 0.7)


@dataclasses.dataclass
class Comp:
    """One domain component, cropped to its bounding box."""

    mask: np.ndarray
    y0: int
    x0: int
    side: str


def thickness(mask: np.ndarray) -> float:
    if not mask.any():
        return 0.0
    return 2 * float(ndimage.distance_transform_edt(np.pad(mask, 1)).max()) * GRID_UM


def domains(ds, sections: dict, sec_of: dict, is_t: np.ndarray, frac: float) -> dict[str, list[Comp]]:
    """The type's domain components per section, as report 4 draws them at ``frac``."""
    secs, counts = np.unique(ds.section[is_t], return_counts=True)
    keep = counts >= MIN_SECTION_CELLS
    secs = secs[keep]
    if len(secs) == 0:
        return {}
    pmin = patch_min(counts[keep])
    surf, at_cells = {}, []
    for s in secs:
        S, m = sections[s], sec_of[s]
        tt = is_t[m]
        share = np.where(S.tissue, S.smooth(tt) / np.maximum(S.all, 1e-9), 0.0)
        surf[s] = share
        p = S.pix[tt]
        at_cells.append(share[p[:, 0], p[:, 1]])
    ref = float(np.median(np.concatenate(at_cells)))
    out = {}
    for s in secs:
        S, m = sections[s], sec_of[s]
        tt = is_t[m]
        lab, nc = ndimage.label(S.tissue & (surf[s] >= frac * ref))
        p = S.pix[tt]
        comp = lab[p[:, 0], p[:, 1]]
        per = np.bincount(comp, minlength=nc + 1)
        ml = np.where(ds.has_ccf[m][tt], ds.ccf_um[m][tt][:, 2], np.nan)
        comps = []
        for c, box in enumerate(ndimage.find_objects(lab), start=1):
            if per[c] < pmin:
                continue
            v = ml[(comp == c) & np.isfinite(ml)]
            if len(v) == 0:
                side = "unknown"
            else:
                left = float(np.mean(v < MIDLINE_ML_UM))
                side = "M" if min(left, 1 - left) >= MIDLINE_SHARE else ("L" if left > 0.5 else "R")
            comps.append(Comp(lab[box] == c, box[0].start, box[1].start, side))
        if comps:
            out[str(s)] = comps
    return out


def single_share(doms: dict[str, list[Comp]], cells: dict[str, int]) -> float:
    """Share of the type's cells in sections where no side has more than one component."""
    ok = tot = 0
    for s, comps in doms.items():
        n = Counter()
        for c in comps:
            for side in ("L", "R") if c.side == "M" else (c.side,):
                n[side] += 1
        tot += cells[s]
        ok += cells[s] * (max(n.values()) <= 1)
    return ok / tot if tot else 0.0


def relation(a: Comp, b: Comp) -> str | None:
    """None when the bounding boxes do not meet."""
    y0, x0 = max(a.y0, b.y0), max(a.x0, b.x0)
    y1 = min(a.y0 + a.mask.shape[0], b.y0 + b.mask.shape[0])
    x1 = min(a.x0 + a.mask.shape[1], b.x0 + b.mask.shape[1])
    if y0 >= y1 or x0 >= x1:
        return None
    # Both on the union box, so the parts outside each other are whole.
    uy0, ux0 = min(a.y0, b.y0), min(a.x0, b.x0)
    uy1 = max(a.y0 + a.mask.shape[0], b.y0 + b.mask.shape[0])
    ux1 = max(a.x0 + a.mask.shape[1], b.x0 + b.mask.shape[1])
    A = np.zeros((uy1 - uy0, ux1 - ux0), dtype=bool)
    B = np.zeros_like(A)
    A[a.y0 - uy0:a.y0 - uy0 + a.mask.shape[0], a.x0 - ux0:a.x0 - ux0 + a.mask.shape[1]] = a.mask
    B[b.y0 - uy0:b.y0 - uy0 + b.mask.shape[0], b.x0 - ux0:b.x0 - ux0 + b.mask.shape[1]] = b.mask
    if thickness(A & B) <= BAND_UM:
        return "abut" if (A & B).any() else None
    a_out, b_out = thickness(A & ~B) <= BAND_UM, thickness(B & ~A) <= BAND_UM
    if a_out and b_out:
        return "same"
    if a_out:
        return "a_in_b"
    if b_out:
        return "b_in_a"
    return "partial"


def pair_relations(da: dict[str, list[Comp]], db: dict[str, list[Comp]]) -> Counter:
    """Per section where both have a domain: its component relations, or abut when none meet."""
    out = Counter()
    for s in da.keys() & db.keys():
        rels = [r for a in da[s] for b in db[s] if (r := relation(a, b)) not in (None, "abut")]
        for r in rels or ["abut"]:
            out[r] += 1
    return out


def summarise_pair(c: Counter) -> dict:
    n = sum(c.values())
    rel, k = c.most_common(1)[0]
    return {"n_obs": n, "counts": dict(c), "relation": rel, "agreement": round(k / n, 3),
            "partial_share": round(c["partial"] / n, 3)}


def setup():
    """Yao at cluster level, the same cells typed at supertype level, and each section's grid."""
    ds = load(DATASET, "cluster")
    cl_types = ds.types.astype(str)
    sup_of_cl = {t: ds.taxonomy.ancestor(t, "supertype") for t in np.unique(cl_types)}
    sup_types = np.array([sup_of_cl[t] or "" for t in cl_types], dtype=object)
    ds_sup = dataclasses.replace(ds, types=sup_types, level="supertype")
    sections, sec_of = {}, {}
    for s in np.unique(ds.section):
        m = np.flatnonzero(ds.section == s)
        sec_of[s] = m
        sections[s] = Section(ds.native_um[m])
    return ds, ds_sup, sup_of_cl, sections, sec_of


def main() -> int:
    census = read(f"r1_census.{DATASET}.cluster.json")
    clusters = sorted({r["type"] for r in census["rows"] if is_neuronal(r["label"])})
    ds, ds_sup, sup_of_cl, sections, sec_of = setup()
    prof = profile(ds, "cluster")
    main_names = scoring._terms(ds).names_at(ds.parcellation_index, prof.region_level)

    def judge(d, t: str) -> dict | None:
        r = type_profile(d, sections, sec_of, None, t, main_names)
        if not r:
            return None
        r.pop("profile")
        is_t = d.types.astype(str) == t
        doms = domains(d, sections, sec_of, is_t, DOMAIN_FRACS[0])
        cells = dict(zip(*np.unique(d.section[is_t].astype(str), return_counts=True), strict=True))
        r["kind"] = classify(r)
        r["single_share"] = round(single_share(doms, cells), 3)
        r["single"] = bool(r["single_share"] >= SINGLE_SHARE)
        r["_is_t"] = is_t
        return r

    units, noted = [], []
    by_sup = defaultdict(list)
    for t in clusters:
        by_sup[sup_of_cl.get(t)].append(t)
    print(len(clusters), "clusters under", len(by_sup), "supertypes", flush=True)
    for sup, kids in sorted(by_sup.items()):
        rs = judge(ds_sup, sup) if sup else None
        sup_unit = rs is not None and rs["kind"] == "discrete" and rs["single"]
        if rs is not None:
            print(f"S {rs['label'][:34]:34} {rs['kind']:8} single {rs['single_share']:.2f} "
                  f"{'UNIT' if sup_unit else '-> clusters'}", flush=True)
            if sup_unit:
                units.append(dict(rs, level="supertype", tier="top", parent=None))
            else:
                noted.append({k: rs[k] for k in ("type", "label", "kind", "single_share")} | {"level": "supertype"})
        for t in kids:
            rc = judge(ds, t)
            if rc is None:
                continue
            ok = rc["kind"] == "discrete" and rc["single"]
            print(f"  C {rc['label'][:32]:32} {rc['kind']:8} single {rc['single_share']:.2f} {'unit' if ok else ''}",
                  flush=True)
            if ok:
                units.append(dict(rc, level="cluster", tier="within" if sup_unit else "top",
                                  parent=sup if sup_unit else None))
            else:
                why = "multi_domain" if rc["kind"] == "discrete" else rc["kind"]
                noted.append({k: rc[k] for k in ("type", "label", "kind", "single_share")}
                             | {"level": "cluster", "why": why, "parent": sup, "parent_unit": sup_unit})
    print(len(units), "units", Counter((u["level"], u["tier"]) for u in units), flush=True)

    by_frac = {}
    for frac in DOMAIN_FRACS:
        doms = {}
        for u in units:
            d = ds_sup if u["level"] == "supertype" else ds
            doms[u["type"]] = domains(d, sections, sec_of, u["_is_t"], frac)
        pairs = []
        for a, b in combinations(units, 2):
            c = pair_relations(doms[a["type"]], doms[b["type"]])
            if not c or set(c) == {"abut"}:
                continue
            # Nesting written as the inner unit inside the outer one.
            if c["b_in_a"] > c["a_in_b"]:
                a, b = b, a
                c = Counter({{"a_in_b": "b_in_a", "b_in_a": "a_in_b"}.get(k, k): v for k, v in c.items()})
            pairs.append({"a": a["type"], "b": b["type"], "a_label": a["label"], "b_label": b["label"],
                          "a_level": a["level"], "b_level": b["level"],
                          "taxonomy": "parent_child" if b["type"] == a.get("parent") or a["type"] == b.get("parent")
                          else ("siblings" if a.get("parent") and a.get("parent") == b.get("parent") else "other"),
                          **summarise_pair(c)})
        by_frac[str(frac)] = pairs
        print(f"domain_frac {frac}: {len(pairs)} pairs that meet beyond an edge;",
              dict(Counter(p["relation"] for p in pairs)), flush=True)
    for p in by_frac[str(DOMAIN_FRACS[0])]:
        if p["partial_share"] > 0:
            print(f"  {p['relation']:7} partial {p['partial_share']:.2f} of {p['n_obs']:2}  "
                  f"{p['a_label'][:30]:30} | {p['b_label'][:30]}", flush=True)
    for u in units:
        u.pop("_is_t")
    write("r6_nesting.json", {"dataset": DATASET, "band_um": BAND_UM, "single_share_min": SINGLE_SHARE,
                              "midline_share": MIDLINE_SHARE, "domain_fracs": list(DOMAIN_FRACS),
                              "units": units, "noted": noted, "pairs": by_frac})
    return 0


if __name__ == "__main__":
    sys.exit(main())
