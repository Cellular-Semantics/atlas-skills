"""Which types are in each structure of a region, and how specific to it they are.

For a region R (a CCF division such as TH, or any term with painted
descendants), every structure painted under R at ``region_level`` and every
type with CCF cells. A (type, structure) pair is reported when at least
``census_min_cells`` of the type's cells are in the structure and its density
there is at least ``census_min_enrichment`` times what it would be if the type
were spread like all cells. Each reported pair is then:

- ``specific``: at least ``census_specific_share`` of the type is in this structure;
- ``group``: not specific, but that share of the type is in the structure's
  group: the smallest MBA term between R and the structure (ILM, ATN, VENT ...
  in the thalamus) whose painted structures all lie in R;
- ``within_region``: neither, but at least ``census_within_share`` of the type is in R;
- ``broad``: most of the type is outside R.

Counts use each cell's painted parcellation, so a type's registration tail is
counted in the neighbouring structure: a structure narrower than about two
tail lengths cannot hold ``census_specific_share`` of any type. The
distance-from-region profile is the measure that allows for the tail.
"""

from __future__ import annotations

import numpy as np

from cell_positions.dataset import Dataset
from cell_positions.profile import Profile
from cell_positions.regions import CcfTerms, RegionError

_UNASSIGNED = "unassigned"


def region_groups(terms: CcfTerms, inside: set[str], structure_curies: set[str]) -> dict[str, list[str]]:
    """MBA terms that group two or more of ``inside`` (structure CURIEs in R) and
    nothing outside R: {group CURIE: member structure CURIEs}. Terms painted
    themselves, and terms covering every structure of R, are not groups."""
    out = {}
    for curie, (cov, desc) in terms.rollup.items():
        if cov not in ("complete", "partial") or curie in terms.painted:
            continue
        structs = {d for d in desc if d in structure_curies}
        if len(structs) >= 2 and structs <= inside and structs != inside:
            out[curie] = sorted(structs)
    return out


def _named(name) -> bool:
    """A real structure, not 'unassigned' or a parent's '<X>-unassigned' remainder."""
    return name != _UNASSIGNED and not str(name).endswith("-unassigned")


def smallest_group(groups: dict[str, list[str]], structure: str) -> str | None:
    holding = [(len(m), g) for g, m in groups.items() if structure in m]
    return min(holding)[1] if holding else None


def _k80(counts: np.ndarray) -> int:
    """Structures needed to hold 80% of a type's cells."""
    c = np.sort(counts[counts > 0])[::-1].cumsum()
    return int(np.searchsorted(c, 0.8 * c[-1] - 1e-9) + 1) if len(c) else 0


def census(ds: Dataset, terms: CcfTerms, prof: Profile, region: str) -> dict:
    curie = terms.resolve(region)
    region_idx, how = terms.indices(curie)
    has = ds.has_ccf & np.isfinite(ds.parcellation_index)
    pidx = ds.parcellation_index[has].astype(np.int64)
    types = ds.types[has].astype(str)
    snames = terms.names_at(pidx, prof.region_level)
    in_region = np.isin(pidx, np.fromiter(region_idx, dtype=np.int64))

    tnames, tcode = np.unique(types, return_inverse=True)
    rnames, rcode = np.unique(snames, return_inverse=True)
    counts = np.zeros((len(tnames), len(rnames)), dtype=np.int64)
    np.add.at(counts, (tcode, rcode), 1)
    n_type = counts.sum(axis=1)
    n_struct = counts.sum(axis=0)
    n_all = int(n_type.sum())
    frac_region = np.bincount(tcode, weights=in_region, minlength=len(tnames)) / np.maximum(n_type, 1)

    # Structures of R: painted under R at region_level, not the "-unassigned" remainder.
    region_structs = sorted({str(s) for s in snames[in_region] if _named(s)})
    if not region_structs:
        raise RegionError(f"{curie} has no painted structures at level {prof.region_level} holding cells")
    # Main region and k80 count named structures only, as the schema says.
    named = np.array([_named(r) for r in rnames])
    held = counts[:, named]
    main = np.where(held.sum(axis=1) > 0, rnames[named][np.argmax(held, axis=1)], None)
    k80 = np.array([_k80(row) for row in held])

    s_curie = {s: terms.acronym_to_curie.get(s) for s in region_structs}
    all_structure_curies = {v[prof.region_level][0] for v in terms.by_index.values() if prof.region_level in v}
    # Every structure painted under R, with cells here or not: a dataset that misses
    # one of a group's members must not lose the group.
    painted_in_r = {terms.by_index[i][prof.region_level][0] for i in region_idx
                    if i in terms.by_index and prof.region_level in terms.by_index[i]}
    groups = region_groups(terms, painted_in_r, all_structure_curies)
    acr = terms.curie_to_acronym
    group_of = {s: smallest_group(groups, c) for s, c in s_curie.items()}
    col = {s: i for i, s in enumerate(rnames)}
    group_cols = {g: [col[acr[m]] for m in members if acr.get(m) in col] for g, members in groups.items()}

    structures = [{"structure": s, "curie": s_curie[s], "n_cells": int(n_struct[col[s]]),
                   "group": acr.get(group_of[s]) if group_of[s] else None, "group_curie": group_of[s]}
                  for s in region_structs]
    rows = []
    for s in region_structs:
        j = col[s]
        expected = n_struct[j] / n_all
        g = group_of[s]
        for i in np.flatnonzero(counts[:, j] >= prof.census_min_cells):
            ft = counts[i, j] / n_type[i]
            enrich = ft / expected
            if enrich < prof.census_min_enrichment:
                continue
            fg = counts[i, group_cols[g]].sum() / n_type[i] if g else None
            if ft >= prof.census_specific_share:
                cat = "specific"
            elif fg is not None and fg >= prof.census_specific_share:
                cat = "group"
            elif frac_region[i] >= prof.census_within_share:
                cat = "within_region"
            else:
                cat = "broad"
            t = str(tnames[i])
            rows.append({"type": t, "label": ds.name(t), "structure": s, "n_in": int(counts[i, j]),
                         "n_type": int(n_type[i]), "frac_type": round(float(ft), 4),
                         "share_of_structure": round(float(counts[i, j] / n_struct[j]), 4),
                         "enrichment": round(float(enrich), 2),
                         "frac_group": None if fg is None else round(float(fg), 4),
                         "frac_region": round(float(frac_region[i]), 4), "k80": int(k80[i]),
                         "main_region": main[i], "category": cat})
    return {"region": curie, "region_acronym": acr.get(curie, region), "region_how": how,
            "n_cells_in_region": int(in_region.sum()),
            "groups": [{"group": acr.get(g, g), "curie": g, "structures": [acr.get(m, m) for m in members]}
                       for g, members in sorted(groups.items(), key=lambda kv: (len(kv[1]), kv[0]))],
            "structures": structures, "rows": rows}
