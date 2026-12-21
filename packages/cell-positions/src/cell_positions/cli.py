"""``cell-positions``: what the convert-cell-positions and score-colocation skills call.

Conversion (convert-cell-positions):

    cell-positions fetch PATH ... [--release-manifest M ...] [--mirror DIR] [--verify]
    cell-positions fetch --spec spec.json                every file a spec reads
    cell-positions inspect FILE [--section COL]          what each column looks like
    cell-positions inspect FILE --coords A B C [--parcellation COL] --volume V
                                                         settle CCF axis order and units
    cell-positions check-spec spec.json [--columns]      schema + rules (+ column names vs headers)
    cell-positions convert spec.json [-o OUT.h5ad] [--manifest-out M]
    cell-positions validate OUT.h5ad [--interop]
    cell-positions qc OUT.h5ad [--level supertype] [--voxel-um 100]

Co-location (score-colocation):

    cell-positions calibrate DATA.h5ad --level supertype -o CAL.json
    cell-positions score DATA.h5ad --calibration CAL.json --pair A B [--pair ...] [--layer 1 2] -o S.json
    cell-positions region-profile DATA.h5ad --level L --type T [--region R] | --all-types  -o R.json
    cell-positions controls DATA.h5ad --calibration CAL.json [--layer2] -o C.json

Domains (call-domains):

    cell-positions domains DATA.h5ad --level L --type T ... | --all-types [--region R]
                           [--mirror none|atlas] [--n-null N] -o D.json
    cell-positions compare-controls C1.json C2.json
    cell-positions check-evidence FILE.colocation-evidence.json
    cell-positions relations                             the claim -> test table

    cell-positions schema NAME

Every command prints JSON on stdout. Paths in specs and manifests are relative
to the data root: ``--data-root``, else ``$CELL_POSITIONS_DATA``, else
``datasets/data`` under the current directory.

Exit codes: 0 ok; 1 could not run (missing file, bad arguments); 2 the spec,
data or output failed a check (the JSON says which).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from cell_positions import __version__, schemas
from cell_positions import spec as specmod
from cell_positions.resources import FITS as MEMORY_FITS


def _data_root(arg: str | None) -> Path:
    return Path(arg or os.environ.get("CELL_POSITIONS_DATA") or "datasets/data")


def _emit(obj) -> None:
    json.dump(obj, sys.stdout, indent=2, default=str)
    sys.stdout.write("\n")


def _fail(message: str, code: int = 1, **extra) -> int:
    _emit({"ok": False, "error": message, **extra})
    return code


def _spec_files(spec: dict) -> list[str]:
    paths = [s["path"] for s in spec["sources"].values()]
    paths += [spec["taxonomy"][k]["path"] for k in ("membership", "terms")]
    if "ccf" in spec:
        paths.append(spec["ccf"]["annotation_volume"]["path"])
        if spec["ccf"]["parcellation_terms"].get("parcellation"):
            paths.append(spec["ccf"]["parcellation_terms"]["parcellation"])
    return paths


def cmd_fetch(a) -> int:
    from cell_positions.abcatlas import ReleaseManifest, fetch_one

    root = _data_root(a.data_root)
    paths = list(a.paths)
    manifest_rels = list(a.release_manifest or [])
    if a.spec:
        try:
            spec, _ = specmod.load(a.spec)
        except specmod.SpecError as exc:
            return _fail("spec has problems", 2, problems=exc.problems)
        paths += _spec_files(spec)
        manifest_rels = manifest_rels or spec.get("release_manifests", [])
    if not paths:
        return _fail("nothing to fetch: give paths or --spec")
    for rel in manifest_rels:
        if not (root / rel).exists():
            fetch_one(rel, root, None, Path(a.mirror) if a.mirror else None)
    manifest = ReleaseManifest.load_many([root / r for r in manifest_rels])
    rows = []
    for rel in dict.fromkeys(paths):
        try:
            rows.append(fetch_one(rel, root, manifest, Path(a.mirror) if a.mirror else None, a.verify))
        except OSError as exc:
            rows.append({"path": rel, "ok": False, "error": str(exc)})
    ok = all(r.get("ok") for r in rows)
    _emit({"ok": ok, "data_root": str(root), "release_manifests": manifest_rels, "files": rows})
    return 0 if ok else 2


def cmd_inspect(a) -> int:
    from cell_positions.probe import probe_coords, profile
    from cell_positions.sampling import sample_csv

    path = Path(a.file)
    if not path.exists():
        return _fail(f"{path} does not exist")
    usecols = None
    if a.coords:
        usecols = list(dict.fromkeys([*a.coords, *([a.parcellation] if a.parcellation else [])]))
    df = sample_csv(path, a.sample, a.seed, dtype=str if not a.coords else None, usecols=usecols)
    out = {"file": str(path), "n_sampled": len(df), "seed": a.seed}
    if a.coords:
        if not a.volume:
            return _fail("--coords needs --volume (the annotation volume, relative to the data root or absolute)")
        from cell_positions.ccf import load_volume

        vol_path = Path(a.volume)
        if not vol_path.is_absolute() and not vol_path.exists():
            vol_path = _data_root(a.data_root) / vol_path
        if not vol_path.exists():
            return _fail(f"annotation volume {vol_path} does not exist (cell-positions fetch)")
        out["coords"] = probe_coords(df, a.coords, load_volume(vol_path, a.resolution_um), a.parcellation)
    else:
        out["columns"] = profile(df, a.section)
    _emit(out)
    return 0


def cmd_check_spec(a) -> int:
    try:
        raw = json.loads(Path(a.spec).read_text())
    except (OSError, ValueError) as exc:
        return _fail(f"cannot read {a.spec}: {exc}")
    # Unresolved assumptions are reported, not failed: a spec is saved in that
    # state while the user is asked. convert refuses to run until they are settled.
    found = specmod.problems(raw, allow_unresolved=True)
    unresolved = specmod.unresolved(raw) if isinstance(raw, dict) and not found else []
    unchecked: list[str] = []
    if a.columns and not found:
        missing, unchecked = specmod.column_problems(raw, _data_root(a.data_root))
        found += missing
    _emit({"ok": not found, "spec": a.spec, "problems": found, "unresolved": unresolved,
           "convertible": not found and not unresolved, "unchecked": unchecked})
    return 2 if found else 0


def cmd_convert(a) -> int:
    from cell_positions.convert import ConversionError, convert

    root = _data_root(a.data_root)
    spec_path = Path(a.spec)
    try:
        spec, _ = specmod.load(spec_path)
    except specmod.SpecError as exc:
        return _fail("spec has problems; nothing converted", 2, problems=exc.problems)
    except OSError as exc:
        return _fail(str(exc))
    out = Path(a.out) if a.out else root / "converted" / f"{spec['dataset']['id']}.h5ad"
    man_out = Path(a.manifest_out) if a.manifest_out else spec_path.parent / "manifest.json"
    try:
        manifest = convert(spec_path, root, out, man_out)
    except ConversionError as exc:
        return _fail(str(exc), 2)
    except (ValueError, KeyError) as exc:
        # The data or the spec disagree in a way convert did not name itself
        # (a taxonomy level that does not exist, duplicate keys in a join column).
        return _fail(f"{type(exc).__name__}: {exc}", 2)
    except OSError as exc:
        return _fail(f"{type(exc).__name__}: {exc}")
    _emit({"ok": True, "h5ad": str(out), "manifest": str(man_out),
           "n_cells_source": manifest["n_cells_source"], "n_cells_output": manifest["n_cells_output"],
           "filters_applied": manifest["filters_applied"], "ccf_missing": manifest["ccf_missing"],
           "n_parcellation_unassigned": manifest["n_parcellation_unassigned"],
           "coverage": manifest["coverage"],
           "next": f"cell-positions validate {out}"})
    return 0


def cmd_validate(a) -> int:
    from cell_positions.validate import validate

    path = Path(a.h5ad)
    if not path.exists():
        return _fail(f"{path} does not exist")
    report = validate(path, _data_root(a.data_root))
    if a.interop:
        from cell_positions.interop import interop_checks

        report["checks"] += interop_checks(path)
        report["ok"] = not any(c["status"] == "fail" for c in report["checks"])
        report["complete"] = not any(c["status"] == "unchecked" for c in report["checks"])
    if a.out:
        Path(a.out).write_text(json.dumps(report, indent=2) + "\n")
    _emit(report)
    return 0 if report["ok"] else 2


def cmd_qc(a) -> int:
    from cell_positions.validate import qc

    path = Path(a.h5ad)
    if not path.exists():
        return _fail(f"{path} does not exist")
    report, rows = qc(path, _data_root(a.data_root), a.level, a.voxel_um, a.min_cells, a.seed)
    if a.out:
        Path(a.out).write_text(json.dumps(report, indent=2) + "\n")
    if a.halves_out and len(rows):
        rows.to_csv(a.halves_out, index=False, float_format="%.4f")
    _emit(report)
    return 0 if report["ok"] else 2


def cmd_schema(a) -> int:
    _emit(schemas.load(a.name))
    return 0


# --- co-location -------------------------------------------------------------------


def _progress(msg: str) -> None:
    sys.stderr.write(msg + "\n")


def _write(doc: dict, out: str | None, summary: dict) -> int:
    if out:
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        from cell_positions.scoring import _json_default

        Path(out).write_text(json.dumps(doc, indent=1, ensure_ascii=False, default=_json_default) + "\n")
        _emit({"ok": True, "out": out, "profile_id": doc.get("profile_id"), **summary})
    else:
        _emit(doc)
    return 0


def _colocation(fn):
    """Common failure handling: bad requests and mismatched profiles come back as JSON."""
    def run(a) -> int:
        from cell_positions.dataset import DatasetError
        from cell_positions.profile import ProfileMismatch
        from cell_positions.regions import RegionError

        try:
            return fn(a)
        except (DatasetError, ProfileMismatch, RegionError) as exc:
            return _fail(str(exc), 2)
        except (OSError, ValueError, KeyError) as exc:
            return _fail(f"{type(exc).__name__}: {exc}")
    return run


def _overrides(a) -> dict:
    out = {}
    if getattr(a, "ladder", None):
        out["ladder_um"] = tuple(float(x) for x in a.ladder.split(","))
    for key in ("seed", "knn_k", "radius_um", "shift_um", "n_shifts"):
        v = getattr(a, key, None)
        if v is not None:
            out[key] = v
    return out


@_colocation
def cmd_calibrate(a) -> int:
    from cell_positions import scoring

    ds = scoring.load_dataset(Path(a.h5ad), _data_root(a.data_root), a.level)
    prof = scoring.profile_for(ds, a.level, _overrides(a))
    cal = scoring.run_calibrate(ds, prof, _progress)
    types = cal["types"]
    return _write(cal, a.out, {"n_types": len(types),
                               "n_reliable": sum(1 for t in types if t["reliable_um"] is not None),
                               "n_diffuse": sum(1 for t in types if t["diffuse"]),
                               "rungs": cal["rungs"]})


def _calibration(path: str) -> dict:
    cal = json.loads(Path(path).read_text())
    if cal.get("kind") != "cell-positions calibration":
        raise ValueError(f"{path} is not a cell-positions calibration")
    return cal


@_colocation
def cmd_score(a) -> int:
    from cell_positions import scoring

    cal = _calibration(a.calibration)
    ds = scoring.load_dataset(Path(a.h5ad), _data_root(a.data_root), cal["level"])
    pairs = [tuple(scoring.resolve_types(ds, list(p))) for p in a.pair or []]
    if a.pairs_file:
        for n, line in enumerate(Path(a.pairs_file).read_text().splitlines(), 1):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            fields = [f.strip() for f in line.split("\t")]
            if len(fields) < 2:
                return _fail(f"{a.pairs_file} line {n}: expected two tab-separated types, got {line!r}")
            pairs.append(tuple(scoring.resolve_types(ds, fields[:2])))
    if not pairs:
        return _fail("no pairs: give --pair A B (accessions or taxonomy names) or --pairs-file")
    doc = scoring.run_score(ds, cal, pairs, tuple(a.layer), _progress)
    return _write(doc, a.out, {"rows": [{k: r.get(k) for k in ("layer", "label_a", "label_b", "scale_um", "category")}
                                         for r in doc["rows"]]})


class _Refused(Exception):
    def __init__(self, message: str, code: int = 1):
        super().__init__(message)
        self.code = code


def _dataset_and_profile(a):
    """The dataset at the level asked for, and the profile: the calibration's if
    one is given (its level must then be the one asked for), else the default."""
    from cell_positions import scoring

    cal = _calibration(a.calibration) if a.calibration else None
    level = a.level or (cal["level"] if cal else None)
    if level is None:
        raise _Refused("give --level, or --calibration to take the level from it")
    if cal and cal["level"] != level:
        raise _Refused(f"--level {level} but the calibration is at {cal['level']}: the profile, and so the "
                       "level and profile_id written into the output, must be the calibration's", 2)
    ds = scoring.load_dataset(Path(a.h5ad), _data_root(a.data_root), level)
    prof = scoring.profile_from_calibration(cal, ds) if cal else scoring.profile_for(ds, level, _overrides(a))
    return ds, prof


@_colocation
def cmd_region_profile(a) -> int:
    import numpy as np

    from cell_positions import scoring

    try:
        ds, prof = _dataset_and_profile(a)
    except _Refused as exc:
        return _fail(str(exc), exc.code)
    if a.all_types:
        counts = {t: int(n) for t, n in zip(*np.unique(ds.types[ds.has_ccf].astype(str), return_counts=True), strict=True)}
        targets = [(t, a.region) for t in sorted(counts) if counts[t] >= prof.region_min_cells]
    else:
        if not a.type:
            return _fail("give --type T (with optional --region R), or --all-types")
        targets = [(t, a.region) for t in scoring.resolve_types(ds, a.type)]
    doc = scoring.run_region_profiles(ds, prof, targets, include_profile=not a.no_density, progress=_progress)
    from collections import Counter

    return _write(doc, a.out, {"n_rows": len(doc["rows"]),
                               "verdicts": dict(Counter(r["verdict"] for r in doc["rows"]))})


@_colocation
def cmd_census(a) -> int:
    from collections import Counter

    from cell_positions import scoring

    try:
        ds, prof = _dataset_and_profile(a)
    except _Refused as exc:
        return _fail(str(exc), exc.code)
    doc = scoring.run_census(ds, prof, a.region)
    return _write(doc, a.out, {"region": doc["region_acronym"], "n_structures": len(doc["structures"]),
                               "n_groups": len(doc["groups"]), "n_rows": len(doc["rows"]),
                               "categories": dict(Counter(r["category"] for r in doc["rows"]))})


@_colocation
def cmd_neighbour_matrix(a) -> int:
    from cell_positions import scoring

    try:
        ds, prof = _dataset_and_profile(a)
    except _Refused as exc:
        return _fail(str(exc), exc.code)
    names = list(a.type or [])
    if a.types_file:
        names += [ln.strip() for ln in Path(a.types_file).read_text().splitlines()
                  if ln.strip() and not ln.strip().startswith("#")]
    # One entry per type: the same type given twice (or by accession and by name) is scored once.
    types = list(dict.fromkeys(scoring.resolve_types(ds, names))) if names else []
    if a.region:
        census = scoring.run_census(ds, prof, a.region)
        types += sorted({r["type"] for r in census["rows"]} - set(types))
    if len(types) < 2:
        return _fail("need at least two types: give --type, --types-file or --region")
    doc = scoring.run_neighbour_matrix(ds, prof, types, _progress)
    from collections import Counter

    return _write(doc, a.out, {"n_types": len(types),
                               "categories": dict(Counter(c for row in doc["category"] for c in row))})


@_colocation
def cmd_domains(a) -> int:
    from collections import Counter

    import numpy as np

    from cell_positions import scoring

    if a.region and not a.all_types:
        return _fail("--region selects types with --all-types; it does not restrict a --type call to the region")
    ds = scoring.load_dataset(Path(a.h5ad), _data_root(a.data_root), a.level)
    if a.all_types:
        if a.region:
            census = scoring.run_census(ds, scoring.profile_for(ds, a.level), a.region)
            types = sorted({r["type"] for r in census["rows"]})
        else:
            types = sorted(str(t) for t in np.unique(ds.types.astype(str)))
    elif a.type:
        types = list(dict.fromkeys(scoring.resolve_types(ds, a.type)))
    else:
        return _fail("give --type T ..., or --all-types (with optional --region R)")
    overrides = {k: v for k, v in (("n_null", a.n_null), ("seed", a.seed)) if v is not None}
    doc = scoring.run_domains(ds, types, mirror=a.mirror, overrides=overrides, progress=_progress)
    rows = doc["rows"]
    return _write(doc, a.out, {"n_rows": len(rows), "scale": doc["scale"],
                               "kinds": dict(Counter(r["kind"] for r in rows)),
                               "layouts": dict(Counter(r["layout"].get("layout") for r in rows
                                                       if r.get("layout", {}).get("status") == "assessed"))})


def cmd_resources(a) -> int:
    from cell_positions import resources

    path = Path(a.h5ad)
    if not path.exists():
        return _fail(f"{path} does not exist")
    try:
        doc = resources.check(path, a.command, n_types=a.n_types, limit_gb=a.limit_gb)
    except (OSError, KeyError) as exc:
        return _fail(f"cannot read the cell count from {path}: {exc}")
    errs = schemas.errors("resources", doc)
    if errs:
        raise RuntimeError(f"internal: resources output does not match its schema: {errs[:5]}")
    _emit(doc)
    return 3 if doc["status"] == "too_large" else 0


@_colocation
def cmd_controls(a) -> int:
    from cell_positions import scoring

    cal = _calibration(a.calibration)
    ds = scoring.load_dataset(Path(a.h5ad), _data_root(a.data_root), cal["level"])
    doc = scoring.run_controls(ds, cal, layer2=a.layer2, progress=_progress)
    summary = {"profile_ok": doc["profile_ok"], "n_unexpected": doc["n_unexpected"],
               "pairs": [{k: r.get(k) for k in ("control", "layer1_category", "layer1_expected", "layer1_ok",
                                                 "layer2_category", "layer2_ok", "status")} for r in doc["pairs"]],
               "regions": [{k: r.get(k) for k in ("control", "verdict", "expected", "ok", "status")} for r in doc["regions"]]}
    _write(doc, a.out, summary)
    return 0


@_colocation
def cmd_compare_controls(a) -> int:
    from cell_positions import scoring

    docs = [json.loads(Path(p).read_text()) for p in (a.first, a.second)]
    _emit(scoring.compare_controls(*docs))
    return 0


def cmd_check_evidence(a) -> int:
    from cell_positions.evidence import check

    path = Path(a.file)
    if not path.exists():
        return _fail(f"{path} does not exist")
    problems = check(path)
    _emit({"ok": not problems, "file": str(path), "problems": problems})
    return 2 if problems else 0


def cmd_relations(a) -> int:
    from cell_positions import relations

    _emit({"relations": relations.RELATIONS, "needs": {k: list(v) for k, v in relations.NEEDS.items()}})
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="cell-positions", description=__doc__.split("\n\n")[0])
    p.add_argument("--version", action="version", version=f"cell-positions {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    def with_root(sp):
        sp.add_argument("--data-root", help="default: $CELL_POSITIONS_DATA, else datasets/data")
        return sp

    f = with_root(sub.add_parser("fetch", help="download ABC Atlas files, checked against the release manifest"))
    f.add_argument("paths", nargs="*", help="S3 relative paths, e.g. metadata/Zhuang-ABCA-1-CCF/20230830/ccf_coordinates.csv")
    f.add_argument("--spec", help="fetch every file this spec reads")
    f.add_argument("--release-manifest", action="append",
                   help="e.g. releases/20261201/manifest.json; repeat to search several, first listing wins")
    f.add_argument("--mirror", help="an existing cache with the same layout to link from instead of downloading")
    f.add_argument("--verify", action="store_true", help="also check MD5 of files already present")
    f.set_defaults(func=cmd_fetch)

    i = with_root(sub.add_parser("inspect", help="profile a source CSV, or score CCF axis-order/unit readings"))
    i.add_argument("file")
    i.add_argument("--sample", type=int, default=50000, help="rows sampled from across the file (default 50000)")
    i.add_argument("--seed", type=int, default=0)
    i.add_argument("--section", help="section column, to find per-section constant columns")
    i.add_argument("--coords", nargs=3, metavar="COL", help="three candidate CCF columns, any order")
    i.add_argument("--parcellation", help="the source's own parcellation index column, for agreement")
    i.add_argument("--volume", help="annotation volume (.nii.gz)")
    i.add_argument("--resolution-um", type=float, default=25.0)
    i.set_defaults(func=cmd_inspect)

    c = sub.add_parser("check-spec", help="check a spec against the schema and rules")
    c.add_argument("spec")
    c.add_argument("--columns", action="store_true",
                   help="also check every column the spec names is in its source file's header "
                        "(reads headers only, under the same data root convert uses)")
    c.add_argument("--data-root")
    c.set_defaults(func=cmd_check_spec)

    v = with_root(sub.add_parser("convert", help="run a spec: write the h5ad and the manifest"))
    v.add_argument("spec")
    v.add_argument("-o", "--out", help="h5ad to write (default <data-root>/converted/<dataset id>.h5ad)")
    v.add_argument("--manifest-out", help="manifest JSON to write (default manifest.json beside the spec)")
    v.set_defaults(func=cmd_convert)

    va = with_root(sub.add_parser("validate", help="check a converted h5ad"))
    va.add_argument("h5ad")
    va.add_argument("--interop", action="store_true", help="also run squidpy neighbours and a SpatialData round trip (needs [interop])")
    va.add_argument("--out", help="also write the report here")
    va.set_defaults(func=cmd_validate)

    q = with_root(sub.add_parser("qc", help="split-half self-recovery in CCF space"))
    q.add_argument("h5ad")
    q.add_argument("--level", default="supertype")
    q.add_argument("--voxel-um", type=float, default=100.0)
    q.add_argument("--min-cells", type=int, default=200)
    q.add_argument("--seed", type=int, default=0)
    q.add_argument("--out", help="also write the report here")
    q.add_argument("--halves-out", help="per-half results CSV")
    q.set_defaults(func=cmd_qc)

    s = sub.add_parser("schema", help="print a JSON Schema")
    s.add_argument("name", choices=schemas.NAMES)
    s.set_defaults(func=cmd_schema)

    def method_args(sp):
        sp.add_argument("--ladder", help="grid sizes in µm, comma-separated (default 50,100,200,400)")
        sp.add_argument("--seed", type=int)

    ca = with_root(sub.add_parser("calibrate", help="per-type ceilings, floors, territories and reliable grid size"))
    ca.add_argument("h5ad")
    ca.add_argument("--level", required=True, help="taxonomy level, e.g. supertype")
    ca.add_argument("-o", "--out", help="calibration JSON (default: print it)")
    method_args(ca)
    ca.set_defaults(func=cmd_calibrate)

    sc = with_root(sub.add_parser("score", help="score pairs of types (Layer 1 territory, Layer 2 neighbours)"))
    sc.add_argument("h5ad")
    sc.add_argument("--calibration", required=True)
    sc.add_argument("--pair", nargs=2, action="append", metavar=("A", "B"),
                    help="two types, by accession or exact taxonomy name; repeat for more")
    sc.add_argument("--pairs-file", help="TSV of type pairs, one per line")
    sc.add_argument("--layer", type=int, nargs="+", choices=(1, 2), default=[1])
    sc.add_argument("-o", "--out")
    sc.set_defaults(func=cmd_score)

    rp = with_root(sub.add_parser("region-profile", help="a type's density by distance from a CCF region"))
    rp.add_argument("h5ad")
    rp.add_argument("--level", help="taxonomy level (default: the calibration's)")
    rp.add_argument("--type", nargs="+", help="types by accession or name")
    rp.add_argument("--region", help="MBA CURIE or CCF acronym (default: each type's main region)")
    rp.add_argument("--all-types", action="store_true",
                    help="every type with enough CCF cells, against --region if given, else its own main region")
    rp.add_argument("--calibration", help="take the profile from this calibration")
    rp.add_argument("--no-density", action="store_true", help="leave the per-bin density profile out")
    rp.add_argument("-o", "--out")
    rp.set_defaults(func=cmd_region_profile)

    ce_ = with_root(sub.add_parser("census", help="types in each structure of a region, and how specific to it they are"))
    ce_.add_argument("h5ad")
    ce_.add_argument("--region", required=True, help="MBA CURIE or CCF acronym, e.g. TH")
    ce_.add_argument("--level", help="taxonomy level (default: the calibration's)")
    ce_.add_argument("--calibration", help="take the profile from this calibration")
    ce_.add_argument("-o", "--out")
    ce_.set_defaults(func=cmd_census)

    nm = with_root(sub.add_parser("neighbour-matrix", help="Layer 2 for every ordered pair of a set of types"))
    nm.add_argument("h5ad")
    nm.add_argument("--type", nargs="+", help="types by accession or name")
    nm.add_argument("--types-file", help="one type per line")
    nm.add_argument("--region", help="also every type the region's census lists")
    nm.add_argument("--level", help="taxonomy level (default: the calibration's)")
    nm.add_argument("--calibration", help="take the profile from this calibration")
    nm.add_argument("-o", "--out")
    nm.set_defaults(func=cmd_neighbour_matrix)

    dm = with_root(sub.add_parser("domains", help="discrete, graded or broad: each type's domain, its edge and its layout"))
    dm.add_argument("h5ad")
    dm.add_argument("--level", required=True, help="taxonomy level, e.g. cluster")
    dm.add_argument("--type", nargs="+", help="types by accession or name")
    dm.add_argument("--all-types", action="store_true", help="every type in the dataset, or with --region every type its census lists")
    dm.add_argument("--region", help="with --all-types: the types a CCF region's census lists (needs CCF)")
    dm.add_argument("--mirror", choices=("none", "atlas"), default="none",
                    help="atlas: judge layout about the CCF midline, in sections holding both hemispheres (default none)")
    dm.add_argument("--n-null", type=int, help="random draws per type for the null (default 5; 0 turns it off)")
    dm.add_argument("--seed", type=int)
    dm.add_argument("-o", "--out")
    dm.set_defaults(func=cmd_domains)

    rs = sub.add_parser("resources", help="estimated peak memory of each command on this dataset, against the memory this process may use")
    rs.add_argument("h5ad")
    rs.add_argument("--n-types", type=int, help="types neighbour-matrix will be given (its memory grows with their square)")
    rs.add_argument("--limit-gb", type=float,
                    help="a memory limit the process cannot see for itself, e.g. an LSF job's -M in GB")
    rs.add_argument("--command", nargs="+", choices=sorted(MEMORY_FITS),
                    help="only these commands (default: all)")
    rs.set_defaults(func=cmd_resources)

    co = with_root(sub.add_parser("controls", help="score the control pairs and regions with a profile"))
    co.add_argument("h5ad")
    co.add_argument("--calibration", required=True)
    co.add_argument("--layer2", action="store_true", help="also Layer 2 for controls that expect it")
    co.add_argument("-o", "--out")
    co.set_defaults(func=cmd_controls)

    cc = sub.add_parser("compare-controls", help="category agreement of two controls reports (same method)")
    cc.add_argument("first")
    cc.add_argument("second")
    cc.set_defaults(func=cmd_compare_controls)

    ce = sub.add_parser("check-evidence", help="check evidence records against the results they cite")
    ce.add_argument("file")
    ce.set_defaults(func=cmd_check_evidence)

    rl = sub.add_parser("relations", help="the literature relations and the tests each needs")
    rl.set_defaults(func=cmd_relations)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
