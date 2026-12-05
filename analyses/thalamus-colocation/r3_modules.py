"""Report 3: can types that sit together pick out thin nuclei that registration blurs?

    packages/cell-positions/.venv/bin/python analyses/thalamus-colocation/r3_modules.py

Per dataset, at cluster level, using native section coordinates throughout
(no registration) except to compare with CCF nuclei at the end:

1. Thin nuclei: thalamic structures whose deepest voxel is at most THIN_UM
   from their own boundary, i.e. narrower than about two registration tails.
2. Neighbourhoods: for every neuronal cell painted in TH, the types of its K
   nearest neuronal TH neighbours in its section. A type's niche profile is
   the mean over its cells (sqrt-transformed). Types with at least MIN_TYPE_CELLS
   cells in TH.
3. Modules: types clustered by cosine distance between niche profiles (average
   linkage), cut at each of CUTS. A module is a set of types whose cells have
   the same neighbours.
4. Patches: per section, a module's cells joined when within PATCH_UM; patches
   of at least MIN_PATCH cells.
5. Matching: for each thin nucleus N and each module or single type X,
   precision = share of X's cells within TAIL_UM of N (signed distance, so
   inside counts), coverage = share of N's neuronal cells that are X's; F1.
   A module beats the best single type when its F1 is higher.
6. Null: the cluster labels shuffled among neuronal TH cells within each
   section, then 2-5 again. Real modules should match thin nuclei better.
Writes results/r3_modules.json.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
from scipy import ndimage
from scipy.cluster.hierarchy import fcluster, linkage
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
from scipy.spatial import cKDTree
from scipy.spatial.distance import pdist

sys.path.insert(0, str(Path(__file__).parent))
from common import DATASETS, REGION, is_neuronal, load, profile, write

from cell_positions import scoring
from cell_positions.ccf import load_volume
from cell_positions.regions import surface_distance

LEVEL = "cluster"
K = 15
MIN_TYPE_CELLS = 30
CUTS = (0.4, 0.5, 0.6)
MAIN_CUT = 0.5
PATCH_UM = 50.0
MIN_PATCH = 15
TAIL_UM = 100.0
THIN_UM = 200.0
MAX_POINTS = 6000
MARGIN_UM = 400.0


def thickness(vol, idx) -> float:
    mask = np.isin(vol.labels, np.fromiter(idx, dtype=vol.labels.dtype))
    nz = np.nonzero(mask)
    box = tuple(slice(max(0, int(a.min()) - 1), int(a.max()) + 2) for a in nz)
    return float(ndimage.distance_transform_edt(mask[box]).max() * vol.resolution_um)


def niche_profiles(xy, sections, codes, n_types):
    """Mean neighbour-type composition per type (each cell's K nearest, itself left out)."""
    sums = np.zeros((n_types, n_types))
    for sec in np.unique(sections):
        m = np.flatnonzero(sections == sec)
        if len(m) <= K:
            continue
        nn = cKDTree(xy[m]).query(xy[m], k=K + 1)[1][:, 1:]
        c = codes[m]
        sums += np.bincount(np.repeat(c, K) * n_types + c[nn].ravel(),
                            minlength=n_types * n_types).reshape(n_types, n_types)
    n = np.bincount(codes, minlength=n_types)
    return sums / np.maximum(n, 1)[:, None] / K


def modules(prof_matrix, cut):
    z = linkage(pdist(np.sqrt(prof_matrix), metric="cosine"), method="average")
    return fcluster(z, t=cut, criterion="distance"), z


def patches(xy, sections, member):
    """Patch id per cell of ``member`` (-1 for cells in patches under MIN_PATCH)."""
    out = np.full(len(xy), -1)
    nxt = 0
    for sec in np.unique(sections[member]):
        m = np.flatnonzero(member & (sections == sec))
        if len(m) < MIN_PATCH:
            continue
        pairs = cKDTree(xy[m]).query_pairs(PATCH_UM, output_type="ndarray")
        g = coo_matrix((np.ones(len(pairs)), (pairs[:, 0], pairs[:, 1])), shape=(len(m), len(m)))
        _n, lab = connected_components(g, directed=False)
        sizes = np.bincount(lab)
        for comp in np.flatnonzero(sizes >= MIN_PATCH):
            out[m[lab == comp]] = nxt
            nxt += 1
    return out


def match(groups: dict[str, np.ndarray], near: np.ndarray, inside: np.ndarray) -> dict:
    """F1 of each group (a boolean over cells) against one nucleus."""
    res = {}
    n_in = inside.sum()
    for name, g in groups.items():
        ng = g.sum()
        if ng == 0 or n_in == 0:
            continue
        precision = (g & near).sum() / ng
        coverage = (g & inside).sum() / n_in
        f1 = 0 if precision + coverage == 0 else 2 * precision * coverage / (precision + coverage)
        res[name] = (round(float(precision), 4), round(float(coverage), 4), round(float(f1), 4), int(ng))
    return res


def run(ds, prof, terms, vol, rng, shuffle=False):
    has = ds.has_ccf & np.isfinite(ds.parcellation_index)
    th_idx, _ = terms.indices(REGION)
    in_th = has & np.isin(np.nan_to_num(ds.parcellation_index, nan=-1).astype(np.int64),
                          np.fromiter(th_idx, dtype=np.int64))
    t_all = ds.types.astype(str)
    names, counts = np.unique(t_all[in_th], return_counts=True)
    keep = [t for t, c in zip(names, counts, strict=True) if c >= MIN_TYPE_CELLS and is_neuronal(ds.name(t))]
    code = {t: i for i, t in enumerate(keep)}
    cells = np.flatnonzero(in_th & np.isin(t_all, keep))
    codes = np.fromiter((code[t] for t in t_all[cells]), dtype=np.int64, count=len(cells))
    xy, sections = ds.native_um[cells], ds.section[cells]
    if shuffle:
        codes = codes.copy()
        for sec in np.unique(sections):
            m = np.flatnonzero(sections == sec)
            codes[m] = rng.permutation(codes[m])
    prof_m = niche_profiles(xy, sections, codes, len(keep))
    return keep, cells, codes, xy, sections, prof_m


def analyse(dataset: str, rng) -> dict:
    ds = load(dataset, LEVEL)
    prof = profile(ds, LEVEL)
    terms = scoring._terms(ds)
    block = ds.ccf_files()["annotation_volume"]
    vol = load_volume(ds.ref_path(block["path"]), block["resolution_um"])
    names_all = terms.names_at(ds.parcellation_index, prof.region_level)

    keep, cells, codes, xy, sections, prof_m = run(ds, prof, terms, vol, rng)
    ccf = ds.ccf_um[cells]
    painted = names_all[cells]
    structures = sorted({s for s in painted if s != "unassigned" and not s.endswith("-unassigned")})
    thin = {}
    for s in structures:
        idx, _ = terms.indices(s)
        th = thickness(vol, idx)
        if th <= THIN_UM:
            vi, ok = vol.voxel_index(ccf)
            flat = np.zeros(len(ccf), dtype=np.int64)
            flat[ok] = np.ravel_multi_index(vi[ok].T, vol.shape)
            d = np.full(len(ccf), np.inf)
            d[ok] = surface_distance(vol, idx, flat[ok])
            thin[s] = {"depth_um": th, "d": d}
    print(dataset, len(keep), "types,", len(cells), "cells; thin nuclei:",
          {s: v["depth_um"] for s, v in thin.items()}, flush=True)

    out = {"profile_id": prof.profile_id, "n_types": len(keep), "n_cells": len(cells),
           "types": [{"type": t, "label": ds.name(t)} for t in keep],
           "thin": {s: {"depth_um": v["depth_um"], "n_cells": int((painted == s).sum())} for s, v in thin.items()},
           "cuts": {}}
    type_groups = {t: codes == i for i, t in enumerate(keep)}
    for cut in CUTS:
        lab, z = modules(prof_m, cut)
        mods = {}
        for m in np.unique(lab):
            members = np.flatnonzero(lab == m)
            mods[f"M{m}"] = members
        groups = {name: np.isin(codes, mem) for name, mem in mods.items() if len(mem) >= 2}
        matches = {}
        for s, v in thin.items():
            near = v["d"] <= TAIL_UM
            inside = painted == s
            mm = match(groups, near, inside)
            tm = match(type_groups, near, inside)
            best_m = max(mm.items(), key=lambda kv: kv[1][2]) if mm else None
            best_t = max(tm.items(), key=lambda kv: kv[1][2]) if tm else None
            matches[s] = {"best_module": None if not best_m else [best_m[0], *best_m[1]],
                          "best_type": None if not best_t else [best_t[0], ds.name(best_t[0]), *best_t[1]],
                          "module_wins": bool(best_m and best_t and best_m[1][2] > best_t[1][2])}
        cut_doc = {"n_modules": len(mods), "n_multi_type": len(groups),
                   "modules": {name: [int(i) for i in mem] for name, mem in mods.items()},
                   "matches": matches}
        if cut == MAIN_CUT:
            cut_doc["linkage"] = z.round(5).tolist()
            # Patches and figure data for each thin nucleus's best module.
            views = {}
            for s, v in thin.items():
                bm = matches[s]["best_module"]
                if not bm:
                    continue
                member = groups[bm[0]]
                pid = patches(xy, sections, member)
                near = v["d"] <= TAIL_UM
                ids = np.unique(pid[pid >= 0])
                pstats = []
                for p in ids:
                    m = pid == p
                    top = np.unique(painted[m], return_counts=True)
                    order = np.argsort(-top[1])[:3]
                    pstats.append({"section": str(sections[m][0]), "n": int(m.sum()),
                                   "near_share": round(float(near[m].mean()), 3),
                                   "structures": [[str(top[0][o]), int(top[1][o])] for o in order]})
                pstats.sort(key=lambda x: -x["n"])
                # The section where most of the module is near the nucleus.
                sec_near = sections[member & near]
                if len(sec_near) == 0:
                    continue
                secs, cnt = np.unique(sec_near, return_counts=True)
                sec = secs[np.argmax(cnt)]
                idx, _ = terms.indices(s)
                mask = np.isin(vol.labels, np.fromiter(idx, dtype=vol.labels.dtype))
                vox = np.argwhere(mask) * vol.resolution_um
                lo, hi = vox.min(axis=0) - MARGIN_UM, vox.max(axis=0) + MARGIN_UM
                in_sec = np.flatnonzero(sections == sec)
                c = ccf[in_sec]
                win = np.all((c[:, 1:] >= lo[1:]) & (c[:, 1:] <= hi[1:]), axis=1)
                pts = in_sec[win]
                if len(pts) > MAX_POINTS:
                    pts = rng.choice(pts, MAX_POINTS, replace=False)
                ap = float(np.median(ccf[sections == sec, 0]))
                res = vol.resolution_um
                api = round(ap / res)
                r0, r1 = int(lo[1] // res), int(hi[1] // res) + 1
                c0, c1 = int(lo[2] // res), int(hi[2] // res) + 1
                sl = vol.labels[api, r0:r1, c0:c1].astype(np.int64)
                from r2_nuclei import outlines
                acr = terms.names_at(np.unique(sl).astype(float), prof.region_level)
                mem_types = sorted({int(x) for x in codes[member]})
                tix = {t: i for i, t in enumerate(mem_types)}
                views[s] = {"module": bm[0], "module_types": [keep[t] for t in mem_types],
                            "module_labels": [ds.name(keep[t]) for t in mem_types],
                            "section": str(sec), "ap_um": round(ap), "dv0_um": r0 * res, "ml0_um": c0 * res,
                            "res_um": res, "shape": list(sl.shape), "edges": outlines(sl),
                            "nucleus_edges": outlines(np.isin(sl, list(idx)).astype(np.int64)),
                            "labels": {int(u): str(a) for u, a in zip(np.unique(sl), acr, strict=True)},
                            "cells": [[round(float(ccf[i, 2])), round(float(ccf[i, 1])),
                                       tix.get(int(codes[i]), -1)] for i in pts],
                            "patches": pstats[:12]}
            cut_doc["views"] = views
        out["cuts"][str(cut)] = cut_doc
        wins = sum(1 for m in matches.values() if m["module_wins"])
        print(f"  cut {cut}: {len(mods)} modules ({len(groups)} with 2+ types); module beats best type in "
              f"{wins}/{len(matches)} thin nuclei", flush=True)

    # Null: labels shuffled within sections.
    null = {}
    _k, _c, ncodes, _xy, _s, nprof = run(ds, prof, terms, vol, rng, shuffle=True)
    for cut in CUTS:
        lab, _z = modules(nprof, cut)
        groups = {f"M{m}": np.isin(ncodes, np.flatnonzero(lab == m)) for m in np.unique(lab)
                  if (lab == m).sum() >= 2}
        f1 = {}
        for s, v in thin.items():
            mm = match(groups, v["d"] <= TAIL_UM, painted == s)
            f1[s] = max((x[2] for x in mm.values()), default=0.0)
        null[str(cut)] = {"n_modules": len(np.unique(lab)), "n_multi_type": len(groups), "best_f1": f1}
        print(f"  null cut {cut}: {len(np.unique(lab))} modules ({len(groups)} with 2+ types)", flush=True)
    out["null"] = null
    return out


def main() -> int:
    rng = np.random.default_rng(0)
    doc = {"level": LEVEL, "k": K, "cuts": list(CUTS), "main_cut": MAIN_CUT, "tail_um": TAIL_UM,
           "thin_um": THIN_UM, "patch_um": PATCH_UM, "min_patch": MIN_PATCH, "datasets": {}}
    for dataset in DATASETS:
        doc["datasets"][dataset] = analyse(dataset, rng)
    write("r3_modules.json", doc)
    return 0


if __name__ == "__main__":
    sys.exit(main())
