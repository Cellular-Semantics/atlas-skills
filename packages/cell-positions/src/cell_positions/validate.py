"""Checks on a converted h5ad, and the split-half QC.

Each check returns pass, fail, warn or unchecked. A check whose reference file
(annotation volume, taxonomy) is not on disk is unchecked, never passed: the
report's ``complete`` says whether everything ran. What these checks catch:
swapped CCF axes and mm left as mm (bounds, painted fraction, round trip),
section coordinates stored as CCF (round trip), labels mapped by the wrong
route (accessions that do not resolve, or do not exist at the declared level),
a dropped or renamed cell ID, a type-specific filter, and counts in the
manifest that do not match the file. What they cannot catch is a wrong label
that is itself a valid accession; the split-half QC is the guard for that.
"""

from __future__ import annotations

import json
from pathlib import Path

import anndata as ad
import numpy as np
import pandas as pd

from cell_positions import __version__, schemas
from cell_positions.ccf import load_volume
from cell_positions.colocation import split_half
from cell_positions.taxonomy import Taxonomy

#: Fail below this agreement between the volume and the stored parcellation index.
ROUNDTRIP_MIN = 0.90
#: Fail when fewer CCF-registered cells than this land in a painted voxel.
PAINTED_MIN = 0.90
#: Native coordinates spanning less than this (µm) on an axis were almost certainly left in mm.
NATIVE_MIN_SPAN_UM = 100.0
#: Self-recovery below this is a warning: Yao reaches 0.82 at supertype / 100 µm.
SELF_RECOVERY_WARN = 0.70

REQUIRED_OBS = ("cell_set_accession", "specimen_id", "section_id", "instance_id")


def _check(cid, status, message, **extra):
    return {"id": cid, "status": status, "message": message, **extra}


def _report(kind: str, path: Path, dataset_id, checks: list[dict]) -> dict:
    report = {
        "report": kind,
        "tool_version": __version__,
        "file": str(path),
        "dataset_id": dataset_id,
        "ok": not any(c["status"] == "fail" for c in checks),
        "complete": not any(c["status"] == "unchecked" for c in checks),
        "checks": checks,
    }
    errs = schemas.errors("qc_report", report)
    if errs:
        raise RuntimeError(f"internal: report does not match its schema: {errs}")
    return report


def _manifest(adata) -> tuple[dict | None, str | None]:
    raw = adata.uns.get("manifest")
    if raw is None:
        return None, "uns['manifest'] is missing"
    if isinstance(raw, bytes):
        raw = raw.decode()
    try:
        return json.loads(raw), None
    except (TypeError, ValueError) as exc:
        return None, f"uns['manifest'] is not a JSON string ({exc})"


def _structure(adata) -> list[dict]:
    out = []
    n = adata.n_obs
    obs = adata.obs
    idx = obs.index
    if idx.name != "cell_id":
        out.append(_check("obs.cell_id", "fail", f"obs index is named {idx.name!r}, not 'cell_id'"))
    elif not idx.is_unique:
        out.append(_check("obs.cell_id", "fail", f"obs index has {int(idx.duplicated().sum())} duplicate cell IDs"))
    elif (idx.astype(str).str.strip() == "").any():
        out.append(_check("obs.cell_id", "fail", "obs index has empty cell IDs"))
    elif pd.Series(idx).astype(str).str.fullmatch(r"\d{1,9}").all() and (
            np.asarray(idx.astype(int)) == np.arange(n)).all():
        out.append(_check("obs.cell_id", "fail", "obs index is 0..n-1: the source cell IDs were replaced by a row number"))
    else:
        out.append(_check("obs.cell_id", "pass", f"{n} unique cell IDs"))

    missing = [c for c in REQUIRED_OBS if c not in obs.columns]
    if missing:
        out.append(_check("obs.required", "fail", f"obs lacks required column(s) {missing}"))
    else:
        bad = []
        if not isinstance(obs["section_id"].dtype, pd.CategoricalDtype):
            bad.append("section_id is not categorical")
        if not pd.api.types.is_integer_dtype(obs["instance_id"].dtype) or obs["instance_id"].isna().any():
            bad.append("instance_id is not a complete integer column")
        for c in ("cell_set_accession", "specimen_id", "section_id"):
            if obs[c].isna().any():
                bad.append(f"{c} has {int(obs[c].isna().sum())} missing values")
        if not bad and pd.MultiIndex.from_arrays([obs["section_id"], obs["instance_id"]]).duplicated().any():
            bad.append("(section_id, instance_id) is not unique")
        out.append(_check("obs.required", "fail" if bad else "pass", "; ".join(bad) or "required obs columns present and typed"))

    x_ok = adata.X is None and adata.n_vars == 0
    out.append(_check("matrix.empty", "pass" if x_ok else "fail",
                      "X is None and var is empty" if x_ok else
                      f"expected no expression matrix; X is {type(adata.X).__name__}, n_vars {adata.n_vars}"))

    sp = adata.obsm.get("spatial")
    if sp is None:
        out.append(_check("obsm.spatial", "fail", "obsm['spatial'] is missing"))
    else:
        sp = np.asarray(sp, dtype=float)
        if sp.shape != (n, 2):
            out.append(_check("obsm.spatial", "fail", f"obsm['spatial'] has shape {sp.shape}, expected ({n}, 2)"))
        elif not np.isfinite(sp).all():
            out.append(_check("obsm.spatial", "fail", f"obsm['spatial'] has {int((~np.isfinite(sp)).any(axis=1).sum())} non-finite rows"))
        else:
            span = sp.max(axis=0) - sp.min(axis=0)
            if (span < NATIVE_MIN_SPAN_UM).any():
                out.append(_check("obsm.spatial", "fail",
                                  f"native coordinates span only {span.round(2).tolist()} µm: they look like mm left unconverted",
                                  value=span.tolist(), threshold=NATIVE_MIN_SPAN_UM))
            else:
                out.append(_check("obsm.spatial", "pass", f"n x 2, finite, span {span.round(0).tolist()} µm"))

    ccf = adata.obsm.get("spatial_ccf")
    if ccf is not None:
        ccf = np.asarray(ccf, dtype=float)
        if ccf.shape != (n, 3):
            out.append(_check("obsm.spatial_ccf", "fail", f"obsm['spatial_ccf'] has shape {ccf.shape}, expected ({n}, 3)"))
        elif "has_ccf" not in obs.columns:
            out.append(_check("obsm.spatial_ccf", "fail", "spatial_ccf present but obs['has_ccf'] is missing"))
        else:
            finite = np.isfinite(ccf).all(axis=1)
            mismatch = int((finite != obs["has_ccf"].to_numpy(dtype=bool)).sum())
            out.append(_check("obsm.spatial_ccf", "fail" if mismatch else "pass",
                              f"has_ccf disagrees with the NaN rows of spatial_ccf for {mismatch} cells" if mismatch
                              else f"n x 3; {int((~finite).sum())} cells without CCF, flagged in has_ccf"))

    attrs = adata.uns.get("spatialdata_attrs")
    if not isinstance(attrs, dict):
        out.append(_check("spatialdata.attrs", "fail", "uns['spatialdata_attrs'] is missing"))
    else:
        bad = []
        if attrs.get("region_key") != "section_id":
            bad.append(f"region_key is {attrs.get('region_key')!r}, not 'section_id'")
        if attrs.get("instance_key") != "instance_id":
            bad.append(f"instance_key is {attrs.get('instance_key')!r}, not 'instance_id'")
        region = attrs.get("region")
        region = [region] if isinstance(region, str) else list(np.asarray(region).astype(str)) if region is not None else []
        if "section_id" in obs.columns and set(region) != set(obs["section_id"].astype(str).unique()):
            bad.append("region does not list exactly the section_id values in obs")
        out.append(_check("spatialdata.attrs", "fail" if bad else "pass", "; ".join(bad) or "region, region_key, instance_key consistent"))
    return out


def _manifest_checks(adata, manifest: dict | None, why: str | None) -> list[dict]:
    if manifest is None:
        return [_check("manifest.schema", "fail", why)]
    errs = schemas.errors("manifest", manifest)
    out = [_check("manifest.schema", "fail" if errs else "pass", "; ".join(errs[:5]) or "matches manifest.schema.json")]
    if errs:
        return out
    bad = []
    n = adata.n_obs
    if manifest["n_cells_output"] != n:
        bad.append(f"n_cells_output {manifest['n_cells_output']} but the file has {n} cells")
    removed = sum(f["n_removed"] for f in manifest["filters_applied"])
    if manifest["n_cells_source"] - removed != manifest["n_cells_output"]:
        bad.append(f"n_cells_source {manifest['n_cells_source']} minus filtered {removed} is not n_cells_output")
    if "section_id" in adata.obs and manifest["coverage"]["n_sections"] != adata.obs["section_id"].nunique():
        bad.append("coverage.n_sections does not match obs")
    if "has_ccf" in adata.obs and manifest.get("ccf_missing") != int((~adata.obs["has_ccf"].astype(bool)).sum()):
        bad.append("ccf_missing does not match obs['has_ccf']")
    acc = manifest["accession"]
    type_cols = {acc["column"]} | ({acc["cross_check"]["column"]} if acc.get("cross_check") else set())
    for f in manifest["filters_applied"]:
        if f["column"] in type_cols and f["op"] != "notna":
            bad.append(f"filter on cell-type column {f['column']!r}: filters must apply to all types alike")
    for a in manifest["assumptions"]:
        if a.get("status") == "unresolved":
            bad.append(f"assumption still unresolved: {a.get('statement')}")
    out.append(_check("manifest.consistent", "fail" if bad else "pass", "; ".join(bad) or "counts, filters and assumptions consistent with the file"))
    return out


def _ccf_checks(adata, manifest: dict | None, data_root: Path) -> list[dict]:
    ccf = adata.obsm.get("spatial_ccf")
    if ccf is None:
        return []
    block = (manifest or {}).get("ccf")
    if not block:
        return [_check("ccf.bounds", "fail", "spatial_ccf present but the manifest has no ccf block")]
    vol_spec = block["annotation_volume"]
    vol_path = data_root / vol_spec["path"]
    if not vol_path.exists():
        msg = f"annotation volume {vol_path} not on disk (cell-positions fetch)"
        return [_check(c, "unchecked", msg) for c in ("ccf.placeholder", "ccf.bounds", "ccf.painted", "ccf.roundtrip")]
    vol = load_volume(vol_path, vol_spec["resolution_um"])
    ccf = np.asarray(ccf, dtype=float)
    has = np.isfinite(ccf).all(axis=1)
    c = ccf[has]
    out = []
    at_origin = int(np.all(c == 0, axis=1).sum())
    out.append(_check("ccf.placeholder", "fail" if at_origin else "pass",
                      f"{at_origin} cells sit exactly at the CCF origin (0, 0, 0): a placeholder for an unregistered "
                      "cell, not a position. Declare it with spatial_ccf.missing_value in the spec" if at_origin
                      else "no cells at the CCF origin placeholder", value=at_origin, threshold=0))
    idx, inb = vol.voxel_index(c)
    n_out = int((~inb).sum())
    out.append(_check("ccf.bounds", "fail" if n_out else "pass",
                      f"{n_out} of {len(c)} CCF positions fall outside the {list(vol.shape)} volume "
                      f"(extent {vol.extent_um.tolist()} µm, axes AP, DV, ML): swapped axes or wrong units" if n_out
                      else f"all {len(c)} CCF positions inside the volume",
                      value=n_out, threshold=0))
    labels = np.full(len(c), -1, dtype=np.int64)
    labels[inb] = vol.labels[idx[inb, 0], idx[inb, 1], idx[inb, 2]]
    painted = float(np.mean(labels > 0)) if len(c) else 0.0
    out.append(_check("ccf.painted", "pass" if painted >= PAINTED_MIN else "fail",
                      f"{painted:.1%} of CCF positions land in a painted voxel",
                      value=round(painted, 4), threshold=PAINTED_MIN))
    if "parcellation_index" not in adata.obs:
        out.append(_check("ccf.roundtrip", "unchecked", "no parcellation_index in obs"))
    elif block["parcellation_index_source"] == "computed":
        out.append(_check("ccf.roundtrip", "unchecked",
                          "parcellation_index was computed from these coordinates, so agreement proves nothing; "
                          "ccf.bounds and ccf.painted are the checks here"))
    else:
        stored = adata.obs["parcellation_index"].to_numpy(dtype=float, na_value=np.nan)[has]
        agree = float(np.mean(labels == stored)) if len(c) else 0.0
        out.append(_check("ccf.roundtrip", "pass" if agree >= ROUNDTRIP_MIN else "fail",
                          f"volume at each cell's spatial_ccf matches its parcellation_index for {agree:.1%} of cells"
                          + ("" if agree >= ROUNDTRIP_MIN else ": suspect swapped axes, wrong units, or non-CCF coordinates"),
                          value=round(agree, 4), threshold=ROUNDTRIP_MIN))
    parc = block["parcellation_terms"].get("parcellation")
    if "parcellation_index" in adata.obs:
        if parc and (data_root / parc).exists():
            known = set(pd.read_csv(data_root / parc, usecols=["parcellation_index"])["parcellation_index"])
            vals = set(adata.obs["parcellation_index"].dropna().astype(int).unique())
            unknown = sorted(vals - known)
            out.append(_check("parcellation.known", "fail" if unknown else "pass",
                              f"parcellation indices not in {parc}: {unknown[:10]}" if unknown
                              else f"all {len(vals)} parcellation indices are in {parc}"))
        else:
            out.append(_check("parcellation.known", "unchecked", "no parcellation.csv on disk to check indices against"))
    return out


def _taxonomy(manifest: dict | None, data_root: Path) -> Taxonomy | None:
    files = {f["role"]: f["path"] for f in (manifest or {}).get("source_files", [])}
    m, t = files.get("taxonomy_membership"), files.get("taxonomy_terms")
    if not m or not t or not (data_root / m).exists() or not (data_root / t).exists():
        return None
    return Taxonomy.from_files(data_root / m, data_root / t)


def _taxonomy_checks(adata, manifest: dict | None, data_root: Path) -> list[dict]:
    if "cell_set_accession" not in adata.obs or manifest is None:
        return []
    tax = _taxonomy(manifest, data_root)
    if tax is None:
        return [_check("taxonomy.resolve", "unchecked", "taxonomy tables not on disk")]
    level = manifest["accession"]["level"]
    known = tax.labels(level)
    used = set(adata.obs["cell_set_accession"].astype(str).unique())
    unknown = sorted(used - known)
    return [_check("taxonomy.resolve", "fail" if unknown else "pass",
                   f"{len(unknown)} accessions are not {level} terms of the taxonomy, e.g. {unknown[:5]}" if unknown
                   else f"all {len(used)} accessions are {level} terms of the taxonomy")]


def validate(path: Path, data_root: Path) -> dict:
    try:
        adata = ad.read_h5ad(path)
    except Exception as exc:
        return _report("validate", path, None, [_check("format.readable", "fail", f"not a readable h5ad: {exc}")])
    manifest, why = _manifest(adata)
    checks = [_check("format.readable", "pass", f"{adata.n_obs} cells")]
    checks += _structure(adata)
    checks += _manifest_checks(adata, manifest, why)
    if manifest is not None and not schemas.errors("manifest", manifest):
        checks += _ccf_checks(adata, manifest, data_root)
        checks += _taxonomy_checks(adata, manifest, data_root)
    dataset_id = (manifest or {}).get("dataset", {}).get("id")
    return _report("validate", path, dataset_id, checks)


def qc(path: Path, data_root: Path, level: str = "supertype", voxel_um: float = 100.0,
       min_cells: int = 200, seed: int = 0) -> tuple[dict, pd.DataFrame]:
    adata = ad.read_h5ad(path)
    manifest, why = _manifest(adata)
    dataset_id = (manifest or {}).get("dataset", {}).get("id")
    cid = "qc.self_recovery"
    if "spatial_ccf" not in adata.obsm:
        return _report("qc", path, dataset_id, [_check(cid, "unchecked", "no spatial_ccf: split-half QC runs in CCF space")]), pd.DataFrame()
    tax = _taxonomy(manifest, data_root)
    if tax is None:
        return _report("qc", path, dataset_id, [_check(cid, "unchecked", why or "taxonomy tables not on disk")]), pd.DataFrame()
    acc = adata.obs["cell_set_accession"].astype(str)
    up = {a: tax.ancestor(a, level) for a in acc.unique()}
    missing = [a for a, v in up.items() if v is None]
    if missing:
        return _report("qc", path, dataset_id, [_check(cid, "fail", f"{len(missing)} accessions have no {level} ancestor, e.g. {missing[:3]}")]), pd.DataFrame()
    labels = acc.map(up).to_numpy()
    rows, summary = split_half(np.asarray(adata.obsm["spatial_ccf"]), labels, voxel_um, min_cells, seed)
    params = {"level": level, "voxel_um": voxel_um, "min_cells": min_cells, "seed": seed,
              "reference": "Yao 2023 WMB MERFISH: 0.824 top-1 at supertype, 100 µm, min 200 cells"}
    if summary["top1_recovery"] is None:
        return _report("qc", path, dataset_id, [_check(cid, "unchecked", f"fewer than two {level}s with ≥{min_cells} cells", details={**params, **summary})]), rows
    v = summary["top1_recovery"]
    status = "pass" if v >= SELF_RECOVERY_WARN else "warn"
    msg = (f"{v:.1%} of {level} halves recover their own other half top-1 ({summary['n_types']} {level}s)"
           + ("" if status == "pass" else "; a sharp drop from ~80% suggests section coordinates used as CCF, "
              "swapped axes, mm/µm, or labels mapped by the wrong route"))
    return _report("qc", path, dataset_id, [_check(cid, status, msg, value=v, threshold=SELF_RECOVERY_WARN,
                                                   details={**params, **summary})]), rows
