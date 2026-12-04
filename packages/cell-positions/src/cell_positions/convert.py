"""Spec → AnnData. Does what the spec says and nothing it does not.

Output layout (one AnnData per dataset, X = None, var empty):

- obs, index ``cell_id``: ``cell_set_accession`` (categorical, finest level the
  source gives), ``specimen_id`` and ``section_id`` (categorical),
  ``instance_id`` (int, cell index within its section, source order),
  optionally ``section_z_um``, ``parcellation_index`` (nullable int; 0 = outside
  any painted region, kept), ``has_ccf``, ``confidence``, and any ``extra_obs``.
- obsm: ``spatial`` (n x 2, native section x, y, µm); optionally ``spatial_ccf``
  (n x 3, AP, DV, ML, µm; NaN rows where a cell has none).
- uns: ``spatialdata_attrs`` (SpatialData's table annotation: region = the
  section ids, region_key = section_id, instance_key = instance_id) and
  ``manifest`` (JSON string; see schemas/manifest.schema.json).

Every cell of the primary source is kept unless a spec filter drops it, and
every filter applies to all types. Row order is the primary source's.
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import anndata as ad
import numpy as np
import pandas as pd

from cell_positions import __version__, schemas
from cell_positions import spec as specmod
from cell_positions.abcatlas import ReleaseManifest, file_record
from cell_positions.ccf import AXES, hemisphere_coverage, load_volume
from cell_positions.probe import UNIT_FACTOR
from cell_positions.taxonomy import Taxonomy


class ConversionError(RuntimeError):
    """The data contradicts the spec (duplicate keys, unmapped labels, missing columns)."""


def _key(src: str, col: str) -> str:
    return f"{src}::{col}"


def _read_sources(spec: dict, data_root: Path) -> tuple[pd.DataFrame, str, dict, dict, int]:
    cols, text = specmod.needed_columns(spec)
    primary = specmod.primary_source(spec)
    frames = {}
    for name, s in spec["sources"].items():
        path = data_root / s["path"]
        if not path.exists():
            raise ConversionError(f"source {name!r}: {path} does not exist (run `cell-positions fetch`)")
        header = list(pd.read_csv(path, nrows=0).columns)
        missing = sorted(cols[name] - set(header))
        if missing:
            raise ConversionError(f"source {name!r} has no column(s) {missing}; its header is {header}")
        # IDs as strings: Zhuang cell_label is a 39-digit integer, and read as a
        # number it loses precision, after which the join quietly matches nothing.
        df = pd.read_csv(path, usecols=sorted(cols[name]), dtype={c: str for c in text[name]},
                         low_memory=False)
        frames[name] = df.rename(columns={c: _key(name, c) for c in df.columns})

    df = frames[primary]
    n_source = len(df)
    cid = _key(primary, spec["cell_id"]["column"])
    dup = df[cid][df[cid].duplicated()]
    if len(dup):
        raise ConversionError(f"cell_id {spec['cell_id']['column']!r} is not unique in {primary!r}: "
                              f"{len(dup)} duplicates, e.g. {list(dup.unique()[:3])}")
    if df[cid].isna().any():
        raise ConversionError(f"cell_id {spec['cell_id']['column']!r} is empty for {int(df[cid].isna().sum())} rows")

    missing_by, unused_by = {}, {}
    for name, s in spec["sources"].items():
        if name == primary:
            continue
        right = frames[name]
        rk = _key(name, s["join_on"]["column"])
        lk = _key(primary, s["join_on"]["primary_column"])
        rdup = right[rk][right[rk].duplicated()]
        if len(rdup):
            raise ConversionError(f"join key {s['join_on']['column']!r} is not unique in {name!r}: "
                                  f"{len(rdup)} duplicates, e.g. {list(rdup.unique()[:3])}")
        present = df[lk].isin(right[rk])
        missing_by[name] = int((~present).sum())
        unused_by[name] = int((~right[rk].isin(df[lk])).sum())
        if missing_by[name] == len(df):
            raise ConversionError(f"no cell of {primary!r} joins to {name!r} on "
                                  f"{s['join_on']['primary_column']!r} = {s['join_on']['column']!r}; "
                                  "check the key columns (and that both are read as text)")
        df = df.merge(right, how="left", left_on=lk, right_on=rk, validate="one_to_one", sort=False)
    return df, primary, missing_by, unused_by, n_source


def _apply_filter(series: pd.Series, op: str, value) -> pd.Series:
    if op == "notna":
        return series.notna()
    if isinstance(value, bool):
        s = series.astype("string").str.strip().str.lower()
        v = str(value).lower()
        return (s == v) if op == "eq" else (s != v) if op == "ne" else _bad_op(op)
    if isinstance(value, int | float):
        s = pd.to_numeric(series, errors="coerce")
    else:
        s = series.astype("string").str.strip()
    return {"eq": s.__eq__, "ne": s.__ne__, "ge": s.__ge__, "gt": s.__gt__,
            "le": s.__le__, "lt": s.__lt__}[op](value).fillna(False).astype(bool)


def _restore_type(series: pd.Series) -> pd.Series:
    """A column read as text (because a filter needed it so) back to bool or number where it is one."""
    if series.dtype != object:
        return series
    s = series.astype("string").str.strip()
    if s.dropna().str.lower().isin(["true", "false"]).all() and s.notna().all():
        return s.str.lower() == "true"
    if s.str.match(r"^0\d").fillna(False).any():
        return series  # leading zeros: an identifier, not a number
    num = pd.to_numeric(s, errors="coerce")
    if num.notna().sum() == s.notna().sum():
        return num
    return series


def _bad_op(op):
    raise ConversionError(f"filter op {op!r} does not apply to a true/false value")


def _coords(df: pd.DataFrame, src: str, columns: list[str], unit: str) -> np.ndarray:
    arr = df[[_key(src, c) for c in columns]].apply(pd.to_numeric, errors="coerce").to_numpy(dtype=float)
    return arr * UNIT_FACTOR[unit]


def convert(spec_path: Path, data_root: Path, out_h5ad: Path, manifest_out: Path | None = None) -> dict:
    spec, sha = specmod.load(spec_path)
    release = ReleaseManifest.load_many([data_root / p for p in spec.get("release_manifests", [])])

    df, primary, missing_by, unused_by, n_source = _read_sources(spec, data_root)

    filters_applied = []
    for f in spec.get("filters", []):
        keep = _apply_filter(df[_key(f["source"], f["column"])], f["op"], f.get("value"))
        filters_applied.append({**f, "n_removed": int((~keep).sum())})
        df = df[keep.to_numpy()]
    df = df.reset_index(drop=True)
    if len(df) == 0:
        raise ConversionError("the filters removed every cell")

    tax_spec = spec["taxonomy"]
    tax = Taxonomy.from_files(data_root / tax_spec["membership"]["path"], data_root / tax_spec["terms"]["path"])
    acc = spec["accession"]
    values = df[_key(acc["source"], acc["column"])]
    accession = tax.map(values, acc["method"], acc["level"])
    unresolved = pd.isna(accession)
    if unresolved.any():
        examples = list(pd.unique(values[unresolved].astype(str))[:5])
        raise ConversionError(f"{int(unresolved.sum())} cells' {acc['column']!r} values map to no "
                              f"{acc['level']} accession by {acc['method']}: e.g. {examples}")
    cross = None
    if "cross_check" in acc:
        cc = acc["cross_check"]
        other = tax.map(df[_key(acc["source"], cc["column"])], cc["method"], acc["level"])
        disagree = accession != other
        n_dis = int(disagree.sum())
        if n_dis:
            i = np.flatnonzero(disagree)[:3]
            ex = [(str(values.iloc[k]), accession[k], str(df[_key(acc["source"], cc["column"])].iloc[k]), other[k])
                  for k in i]
            raise ConversionError(f"accession cross-check failed for {n_dis} cells: "
                                  f"({acc['column']}, via {acc['method']}, {cc['column']}, via {cc['method']}) e.g. {ex}")
        cross = {"method": cc["method"], "column": cc["column"], "n_disagree": 0}

    sp = spec["spatial"]
    spatial = _coords(df, sp["source"], sp["columns"], sp["unit"])
    bad = ~np.all(np.isfinite(spatial), axis=1)
    if bad.any():
        raise ConversionError(f"{int(bad.sum())} cells have no native section coordinates "
                              f"in {sp['columns']}; spatial is required for every cell")

    # astype(str) would turn a missing ID into the section or specimen "nan".
    for key in ("specimen_id", "section_id"):
        col = df[_key(spec[key]["source"], spec[key]["column"])]
        blank = col.isna() | (col.astype("string").str.strip() == "")
        if blank.any():
            raise ConversionError(f"{int(blank.sum())} cells have no {key} ({spec[key]['column']!r} in "
                                  f"{spec[key]['source']!r}); every cell needs one. A {key} from a joined "
                                  "source is missing for cells that did not join")
    cell_ids = df[_key(primary, spec["cell_id"]["column"])].astype(str).to_numpy()
    section = df[_key(spec["section_id"]["source"], spec["section_id"]["column"])].astype(str)
    obs = pd.DataFrame(index=pd.Index(cell_ids, name="cell_id"))
    obs["cell_set_accession"] = pd.Categorical(accession.astype(str))
    obs["specimen_id"] = pd.Categorical(
        df[_key(spec["specimen_id"]["source"], spec["specimen_id"]["column"])].astype(str).to_numpy())
    obs["section_id"] = pd.Categorical(section.to_numpy())
    obs["instance_id"] = section.groupby(section, sort=False).cumcount().to_numpy(dtype=np.int64)
    if "section_z" in spec:
        sz = spec["section_z"]
        obs["section_z_um"] = (pd.to_numeric(df[_key(sz["source"], sz["column"])], errors="coerce")
                               .to_numpy(dtype=float) * UNIT_FACTOR[sz["unit"]])

    obsm = {"spatial": spatial}
    ccf_block, ccf_missing, n_unassigned = None, None, None
    spaces = {"spatial": {
        "description": "native section coordinates (in-plane x, y), before registration",
        "unit": "um", "axes": ["x", "y"], "source_columns": sp["columns"], "source_unit": sp["unit"]}}
    if "section_z" in spec:
        spaces["section_z"] = {"source_column": spec["section_z"]["column"], "source_unit": spec["section_z"]["unit"]}
    source_files = [file_record(name, s["path"], data_root, release, s.get("release"))
                    for name, s in spec["sources"].items()]
    source_files += [file_record("taxonomy_" + k, tax_spec[k]["path"], data_root, release, tax_spec[k].get("release"))
                     for k in ("membership", "terms")]

    if "spatial_ccf" in spec:
        sc = spec["spatial_ccf"]
        ccf = _coords(df, sc["source"], sc["columns"], sc["unit"])
        if "missing_value" in sc:
            placeholder = np.all(ccf == sc["missing_value"] * UNIT_FACTOR[sc["unit"]], axis=1)
            ccf[placeholder] = np.nan
        has = np.all(np.isfinite(ccf), axis=1)
        ccf[~has] = np.nan
        obsm["spatial_ccf"] = ccf
        obs["has_ccf"] = has
        ccf_missing = int((~has).sum())
        spaces["spatial_ccf"] = {"description": "Allen CCF coordinates (deformable registration)",
                                 "unit": "um", "axes": list(AXES), "source_columns": sc["columns"],
                                 "source_unit": sc["unit"]}
        cspec = spec["ccf"]
        vol_path = data_root / cspec["annotation_volume"]["path"]
        if "parcellation_index" in spec:
            pr = spec["parcellation_index"]
            pi = pd.to_numeric(df[_key(pr["source"], pr["column"])], errors="coerce")
            index_source = "source"
        else:
            if not vol_path.exists():
                raise ConversionError(f"parcellation_index must be computed but the volume {vol_path} is missing")
            vol = load_volume(vol_path, cspec["annotation_volume"]["resolution_um"])
            got = vol.lookup(ccf)
            pi = pd.Series(np.where(got >= 0, got, np.nan))
            index_source = "computed"
        obs["parcellation_index"] = pd.array(pi.to_numpy(), dtype="Int32")
        n_unassigned = int((obs["parcellation_index"] == 0).sum())
        vol_md5 = None
        if release and release.get(cspec["annotation_volume"]["path"]):
            vol_md5 = release.get(cspec["annotation_volume"]["path"]).md5
        ccf_block = {
            "ccf_version": cspec["version"],
            "annotation_volume": {**cspec["annotation_volume"], "md5": vol_md5},
            "parcellation_terms": cspec["parcellation_terms"],
            "parcellation_index_source": index_source,
        }
        if vol_path.exists():
            source_files.append(file_record("annotation_volume", cspec["annotation_volume"]["path"], data_root,
                                            release, cspec["annotation_volume"].get("release")))
        parc = cspec["parcellation_terms"].get("parcellation")
        if parc and (data_root / parc).exists():
            source_files.append(file_record("parcellation", parc, data_root, release,
                                            cspec["parcellation_terms"].get("release")))

    if "confidence" in spec:
        c = spec["confidence"]
        obs["confidence"] = pd.to_numeric(df[_key(c["source"], c["column"])], errors="coerce").to_numpy(dtype=np.float32)
    for e in spec.get("extra_obs", []):
        obs[e["name"]] = _restore_type(df[_key(e["source"], e["column"])]).to_numpy()

    coverage = {"n_sections": int(obs["section_id"].nunique()),
                "n_specimens": int(obs["specimen_id"].nunique()),
                "ap_extent_um": None, "ml_extent_um": None}
    if "spatial_ccf" in obsm and np.isfinite(obsm["spatial_ccf"]).any():
        c = obsm["spatial_ccf"]
        coverage["ap_extent_um"] = [round(float(np.nanmin(c[:, 0])), 1), round(float(np.nanmax(c[:, 0])), 1)]
        coverage["ml_extent_um"] = [round(float(np.nanmin(c[:, 2])), 1), round(float(np.nanmax(c[:, 2])), 1)]
        coverage.update(hemisphere_coverage(c[:, 2]))

    manifest = {
        "manifest_version": "0.1",
        "dataset": spec["dataset"],
        "ccf": ccf_block,
        "coordinate_spaces": spaces,
        "accession": {"method": acc["method"], "column": acc["column"], "level": acc["level"],
                      "n_unresolved": 0, "cross_check": cross,
                      "n_accessions": int(obs["cell_set_accession"].nunique())},
        "source_files": source_files,
        "filters_applied": filters_applied,
        "n_cells_source": n_source,
        "n_cells_output": len(obs),
        "n_cells_joined_missing": missing_by,
        "n_cells_joined_unused": unused_by,
        "ccf_missing": ccf_missing,
        "n_parcellation_unassigned": n_unassigned,
        "coverage": coverage,
        "assumptions": spec["assumptions"],
        "spec_path": str(spec_path),
        "spec_sha256": sha,
        "converted_by": {"tool": "cell-positions", "version": __version__},
        "converted_on": dt.datetime.now(dt.UTC).date().isoformat(),
    }
    errs = schemas.errors("manifest", manifest)
    if errs:
        raise ConversionError(f"internal: the manifest does not match its schema: {errs}")

    adata = ad.AnnData(obs=obs, obsm=obsm)
    adata.uns["spatialdata_attrs"] = {"region": list(obs["section_id"].cat.categories),
                                      "region_key": "section_id", "instance_key": "instance_id"}
    adata.uns["manifest"] = json.dumps(manifest)
    out_h5ad.parent.mkdir(parents=True, exist_ok=True)
    adata.write_h5ad(out_h5ad, compression="gzip")
    if manifest_out is not None:
        manifest_out.parent.mkdir(parents=True, exist_ok=True)
        manifest_out.write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest
