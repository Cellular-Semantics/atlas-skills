"""``cell-positions``: what the convert-cell-positions skill calls.

    cell-positions fetch PATH ... [--release-manifest M ...] [--mirror DIR] [--verify]
    cell-positions fetch --spec spec.json                every file a spec reads
    cell-positions inspect FILE [--section COL]          what each column looks like
    cell-positions inspect FILE --coords A B C [--parcellation COL] --volume V
                                                         settle CCF axis order and units
    cell-positions check-spec spec.json [--columns]      schema + rules (+ column names vs headers)
    cell-positions convert spec.json [-o OUT.h5ad] [--manifest-out M]
    cell-positions validate OUT.h5ad [--interop]
    cell-positions qc OUT.h5ad [--level supertype] [--voxel-um 100]
    cell-positions schema {conversion_spec,manifest,qc_report}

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
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
