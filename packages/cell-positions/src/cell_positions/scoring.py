"""The co-location commands' work: calibrate, score pairs, profile regions, run controls.

Each returns a JSON-ready document carrying its profile and ``profile_id``;
the CLI writes them. A calibration is tied to one dataset conversion
(``data_sha256``) and one profile; scoring with a calibration made on other
data, or with other parameters, is refused.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from cell_positions import __version__, controls, schemas
from cell_positions import census as census_mod
from cell_positions import dataset as dsmod
from cell_positions.ccf import load_volume
from cell_positions.neighbours import neighbour_matrix, score_pairs
from cell_positions.profile import Profile, ProfileMismatch
from cell_positions.regions import (
    CcfTerms,
    RegionContext,
    RegionError,
    distance_profile,
    main_region,
    surface_distance,
)
from cell_positions.territory import Scorer, calibrate

CCF_TERMS = ("metadata/Allen-CCF-2020/{release}/parcellation_to_parcellation_term_membership.csv",
             "metadata/Allen-CCF-2020/{release}/parcellation_term.csv")


def _doc(kind: str, prof: Profile, ds: dsmod.Dataset, **body) -> dict:
    return {"kind": kind, "tool_version": __version__, "dataset_id": ds.dataset_id,
            "data_sha256": ds.data_sha256, "level": prof.level,
            "profile": prof.as_dict(), "profile_id": prof.profile_id, **body}


def load_dataset(h5ad: Path, data_root: Path, level: str) -> dsmod.Dataset:
    return dsmod.load(h5ad, data_root, level)


def profile_for(ds: dsmod.Dataset, level: str, overrides: dict | None = None) -> Profile:
    return Profile(dataset_id=ds.dataset_id, data_sha256=ds.data_sha256, level=level).with_overrides(**(overrides or {}))


def profile_from_calibration(cal: dict, ds: dsmod.Dataset) -> Profile:
    prof = Profile.from_dict(cal["profile"])
    if prof.profile_id != cal["profile_id"]:
        raise ProfileMismatch("calibration profile_id does not match its own parameters")
    if prof.data_sha256 != ds.data_sha256 or prof.dataset_id != ds.dataset_id:
        raise ProfileMismatch(f"calibration was made on {prof.dataset_id} ({prof.data_sha256[:12]}), "
                              f"not on {ds.dataset_id} ({ds.data_sha256[:12]}): recalibrate")
    if prof.level != ds.level:
        raise ProfileMismatch(f"calibration is at {prof.level} level, the dataset was loaded at {ds.level}")
    return prof


def resolve_types(ds: dsmod.Dataset, names: list[str]) -> list[str]:
    """Accessions for accessions or exact taxonomy names, at the dataset's level."""
    present = {str(t) for t in np.unique(ds.types.astype(str))}
    by_name = {ds.name(t): t for t in present}
    out = []
    for n in names:
        if n in present:
            out.append(n)
        elif n in by_name:
            out.append(by_name[n])
        else:
            level_terms = ds.taxonomy.labels(ds.level)
            if n in level_terms:
                out.append(n)  # a real term with no cells here: scored as not assessable
            else:
                raise dsmod.DatasetError(f"{n!r} is not a {ds.level} accession or name in this taxonomy")
    return out


def run_calibrate(ds: dsmod.Dataset, prof: Profile, progress=None) -> dict:
    cal = calibrate(ds, prof, progress)
    cal.update(tool_version=__version__, data_sha256=ds.data_sha256)
    _check("calibration", cal)
    return cal


def run_score(ds: dsmod.Dataset, cal: dict, pairs: list[tuple[str, str]], layers=(1,), progress=None) -> dict:
    prof = profile_from_calibration(cal, ds)
    rows = []
    if 1 in layers:
        scorer = Scorer(ds, prof, cal, region_names=_cell_regions(ds, prof))
        rows += [scorer.score(a, b) for a, b in pairs]
    if 2 in layers:
        rows += score_pairs(ds, prof, pairs, progress)
    doc = _doc("cell-positions scores", prof, ds, rows=rows)
    _check("scores", doc)
    return doc


def _terms(ds: dsmod.Dataset) -> CcfTerms:
    release = ds.ccf_files()["parcellation_terms"]["release"]
    m, t = (ds.ref_path(p.format(release=release)) for p in CCF_TERMS)
    return CcfTerms.from_files(m, t)


def _cell_regions(ds: dsmod.Dataset, prof: Profile) -> np.ndarray | None:
    if ds.parcellation_index is None:
        return None
    try:
        return _terms(ds).names_at(ds.parcellation_index, prof.region_level)
    except dsmod.DatasetError:
        return None


def run_region_profiles(ds: dsmod.Dataset, prof: Profile, targets: list[tuple[str, str | None]],
                        include_profile: bool = True, progress=None) -> dict:
    """``targets``: (type accession, region or None for the type's main region)."""
    if ds.ccf_um is None or not ds.has_ccf.any():
        raise dsmod.DatasetError(f"{ds.dataset_id} has no CCF coordinates: region profiles need them")
    if ds.parcellation_index is None:
        raise dsmod.DatasetError(f"{ds.dataset_id} has no obs['parcellation_index']: region profiles need each "
                                 "cell's region (re-run convert with the CCF block in the spec)")
    terms = _terms(ds)
    block = ds.ccf_files()["annotation_volume"]
    vol = load_volume(ds.ref_path(block["path"]), block["resolution_um"])
    has = ds.has_ccf
    ccf, types = ds.ccf_um[has], ds.types[has].astype(str)
    names = terms.names_at(ds.parcellation_index[has], prof.region_level)
    conf = ds.confidence[has] if ds.confidence is not None else None
    ctx = RegionContext(ccf, names, vol, terms, prof)
    codes_names, codes = np.unique(types, return_inverse=True)
    code_of = {n: i for i, n in enumerate(codes_names)}

    # Resolve every target first, then work region by region: a distance volume
    # is ~300 MB at 25 µm, so only one is held at a time.
    rows: list[dict | None] = [None] * len(targets)
    by_region: dict[str, list[int]] = {}
    for i, (t, region) in enumerate(targets):
        base = {"type": t, "label": ds.name(t), "profile_id": prof.profile_id}
        is_t = codes == code_of[t] if t in code_of else np.zeros(len(codes), dtype=bool)
        target = region or main_region(names[is_t])
        if target is None:
            rows[i] = {**base, "region": None, "verdict": "not_assessable", "reason": "no cells in any painted region"}
            continue
        try:
            by_region.setdefault(terms.resolve(target), []).append(i)
        except RegionError as exc:
            rows[i] = {**base, "region": target, "verdict": "not_assessable", "reason": str(exc)}
    done = 0
    for curie, members in by_region.items():
        try:
            idx, how = terms.indices(curie)
            dist = surface_distance(vol, idx, ctx.sampled)
        except RegionError as exc:
            for i in members:
                t = targets[i][0]
                rows[i] = {"type": t, "label": ds.name(t), "profile_id": prof.profile_id, "region": curie,
                           "verdict": "not_assessable", "reason": str(exc)}
            continue
        acr = terms.curie_to_acronym.get(curie, curie)
        for i in members:
            t, region = targets[i]
            is_t = codes == code_of[t] if t in code_of else np.zeros(len(codes), dtype=bool)
            res = distance_profile(ctx, curie, dist, is_t, conf)
            if not include_profile:
                res.pop("density_profile", None)
            for s in res.get("secondary_regions", []):
                s["curie"] = terms.acronym_to_curie.get(s["region"])
            rows[i] = {"type": t, "label": ds.name(t), "profile_id": prof.profile_id, "region": curie,
                       "region_acronym": acr, "region_how": how, "target_was_main_region": region is None, **res}
            done += 1
        if progress:
            progress(f"{done}/{len(targets)} profiled ({len(by_region)} regions)")
    doc = _doc("cell-positions region profiles", prof, ds, rows=rows)
    _check("region_profiles", doc)
    return doc


def run_census(ds: dsmod.Dataset, prof: Profile, region: str) -> dict:
    if ds.ccf_um is None or not ds.has_ccf.any() or ds.parcellation_index is None:
        raise dsmod.DatasetError(f"{ds.dataset_id} has no CCF coordinates or no obs['parcellation_index']: "
                                 "a census needs each cell's region")
    doc = _doc("cell-positions region census", prof, ds, **census_mod.census(ds, _terms(ds), prof, region))
    _check("region_census", doc)
    return doc


def run_domains(ds: dsmod.Dataset, types: list[str], mirror: str = "none", overrides: dict | None = None,
                progress=None) -> dict:
    """Domain calls for ``types``. The atlas layer runs when the cells carry a
    parcellation and the CCF term tables are on disk; the symmetry layer when
    ``mirror`` is "atlas" (it then needs CCF coordinates)."""
    import pandas as pd

    from cell_positions import domains

    index = domains.section_index(ds.section)
    spacing = domains.cell_spacing(ds.native_um, index)
    prof = domains.DomainProfile(ds.dataset_id, ds.data_sha256, ds.level, spacing, mirror=mirror).with_overrides(
        **(overrides or {}))
    structure = _cell_regions(ds, prof)
    has_ccf = ds.ccf_um is not None and bool(ds.has_ccf.any())
    ml = np.where(ds.has_ccf, ds.ccf_um[:, 2], np.nan) if has_ccf else None
    meas = domains.Measurer(domains.Cells(ds.native_um, ds.section, structure, ml), prof, index)
    # Integer codes, and one mask at a time: masks for every type would grow with their number.
    codes, uniques = pd.factorize(ds.types)
    code_of = {str(u): k for k, u in enumerate(uniques)}
    pairs = ((t, codes == code_of.get(t, -2)) for t in types)
    rows = domains.call_domains(meas, pairs, {t: ds.name(t) for t in types}, progress)
    n_both = sum(1 for v in meas.both_sides.values() if v)
    doc = _doc("cell-positions domain profiles", prof, ds, scale=prof.scale(),
               layers={"atlas": structure is not None,
                       "symmetry": {"mirror": prof.mirror, "n_sections": len(meas.sections),
                                    "n_sections_both_sides": n_both if prof.mirror == "atlas" and has_ccf else None}},
               rows=rows)
    _check("domain_profiles", doc)
    return doc


def run_neighbour_matrix(ds: dsmod.Dataset, prof: Profile, types: list[str], progress=None) -> dict:
    doc = _doc("cell-positions neighbour matrix", prof, ds, **neighbour_matrix(ds, prof, types, progress))
    _check("neighbour_matrix", doc)
    return doc


def run_controls(ds: dsmod.Dataset, cal: dict, layer2: bool = False, regions: bool = True, progress=None) -> dict:
    prof = profile_from_calibration(cal, ds)
    pair_rows, region_rows = [], []
    resolved = []
    resolve = controls.Resolver(ds)
    for a_name, b_name, exp1, exp2 in controls.PAIRS:
        a, b = resolve(a_name), resolve(b_name)
        resolved.append((a_name, b_name, a, b, exp1, exp2))
    scorer = Scorer(ds, prof, cal, region_names=_cell_regions(ds, prof))
    l2 = {}
    if layer2:
        want = [(a, b) for *_n, a, b, _e1, e2 in resolved if a and b and e2]
        for r in score_pairs(ds, prof, want, progress):
            l2[(r["type_a"], r["type_b"])] = r
    for a_name, b_name, a, b, exp1, exp2 in resolved:
        if not (a and b):
            pair_rows.append({"control": f"{a_name} | {b_name}", "status": "missing",
                              "reason": "type(s) not in this dataset at this level"})
            continue
        r1 = scorer.score(a, b)
        row = {"control": f"{a_name} | {b_name}", "type_a": a, "type_b": b,
               "label_a": ds.name(a), "label_b": ds.name(b),
               "layer1_category": r1["category"], "layer1_expected": sorted(exp1),
               "layer1_ok": controls.check_pair(r1, exp1), "scale_um": r1.get("scale_um"),
               "layer1": r1}
        if exp2 and (a, b) in l2:
            row.update(layer2_category=l2[(a, b)]["category"], layer2_expected=sorted(exp2),
                       layer2_ok=controls.check_pair(l2[(a, b)], exp2), layer2=l2[(a, b)])
        pair_rows.append(row)
    if regions and ds.parcellation_index is not None:
        targets, expected = [], []
        for name, region, exp in controls.REGIONS:
            t = resolve(name)
            if t:
                targets.append((t, region))
                expected.append(exp)
            else:
                region_rows.append({"control": f"{name} in {region}", "status": "missing"})
        prof_doc = run_region_profiles(ds, prof, targets, include_profile=False)
        for r, exp in zip(prof_doc["rows"], expected, strict=True):
            region_rows.append({"control": f"{r['label']} in {r.get('region_acronym', r['region'])}",
                                "verdict": r["verdict"], "expected": sorted(exp),
                                "ok": r["verdict"] in exp, "profile": r})
    checked = [r.get("layer1_ok") for r in pair_rows if r.get("layer1_ok") is not None]
    checked += [r.get("layer2_ok") for r in pair_rows if r.get("layer2_ok") is not None]
    checked += [r["ok"] for r in region_rows if "ok" in r]
    doc = _doc("cell-positions controls", prof, ds, pairs=pair_rows, regions=region_rows,
               n_checked=len(checked), n_unexpected=int(sum(1 for c in checked if c is False)),
               profile_ok=all(checked) if checked else None)
    _check("controls", doc)
    return doc


def compare_controls(a: dict, b: dict) -> dict:
    """Category-level agreement of two controls reports (e.g. Yao vs Zhuang)."""
    pa, pb = Profile.from_dict(a["profile"]), Profile.from_dict(b["profile"])
    if not pa.same_method(pb):
        raise ProfileMismatch("the two controls reports used different method parameters; "
                              "only categories from the same method are comparable")
    bb = {r["control"]: r for r in b["pairs"]}
    rows = []
    for r in a["pairs"]:
        o = bb.get(r["control"])
        if not o or "layer1_category" not in r or "layer1_category" not in o:
            rows.append({"control": r["control"], "agree": None})
            continue
        rows.append({"control": r["control"], a["dataset_id"]: r["layer1_category"],
                     b["dataset_id"]: o["layer1_category"], "agree": r["layer1_category"] == o["layer1_category"]})
    return {"kind": "cell-positions controls comparison", "datasets": [a["dataset_id"], b["dataset_id"]],
            "method_profile": pa.method(), "rows": rows,
            "n_agree": sum(1 for r in rows if r["agree"]), "n_compared": sum(1 for r in rows if r["agree"] is not None)}


def _check(name: str, doc: dict) -> None:
    errs = schemas.errors(name, json.loads(json.dumps(doc, default=_json_default)))
    if errs:
        raise RuntimeError(f"internal: {name} output does not match its schema: {errs[:5]}")


def _json_default(o):
    if isinstance(o, np.integer | np.floating):
        return o.item()
    if isinstance(o, np.ndarray):
        return o.tolist()
    raise TypeError(type(o))
