"""A converted dataset, read for scoring: positions, types at a level, regions.

Everything is taken from the h5ad and the reference files its manifest names
(relative to the data root): the taxonomy, the annotation volume and the CCF
term tables. Types are the ancestors at ``level`` of each cell's
``cell_set_accession``.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import anndata as ad
import numpy as np
import pandas as pd

from cell_positions.taxonomy import Taxonomy


class DatasetError(ValueError):
    """The dataset or its reference files cannot support the request."""


@dataclass
class Dataset:
    path: Path
    data_root: Path
    manifest: dict
    taxonomy: Taxonomy
    level: str
    #: Per cell, all cells: type accession at ``level`` (object array).
    types: np.ndarray
    ccf_um: np.ndarray | None
    has_ccf: np.ndarray
    native_um: np.ndarray
    section: np.ndarray
    parcellation_index: np.ndarray | None
    confidence: np.ndarray | None

    @property
    def dataset_id(self) -> str:
        return self.manifest["dataset"]["id"]

    @property
    def data_sha256(self) -> str:
        return self.manifest["spec_sha256"]

    def name(self, accession: str) -> str:
        return self.taxonomy.name_of(accession) or accession

    def ref_path(self, rel: str) -> Path:
        p = self.data_root / rel
        if not p.exists():
            raise DatasetError(f"reference file {p} is not on disk (cell-positions fetch)")
        return p

    def ccf_files(self) -> dict:
        block = self.manifest.get("ccf")
        if not block:
            raise DatasetError(f"{self.dataset_id} has no CCF coordinates")
        return block


def parent_level(tax: Taxonomy, level: str) -> str | None:
    """The level above ``level`` in the taxonomy's own order, or None at the top."""
    t = tax.terms
    if "term_set_order" in t.columns:
        order = (t[["cluster_annotation_term_set_name", "term_set_order"]].drop_duplicates()
                 .assign(o=lambda d: pd.to_numeric(d["term_set_order"], errors="coerce"))
                 .sort_values("o")["cluster_annotation_term_set_name"].tolist())
    else:
        order = tax.levels()
    # Only levels that are part of the cluster hierarchy (neurotransmitter is a side set).
    clusters = set(tax.membership["cluster_annotation_term_set_name"])
    order = [lv for lv in order if lv in clusters]
    if level not in order:
        raise DatasetError(f"taxonomy has no level {level!r}; levels are {order}")
    i = order.index(level)
    return order[i - 1] if i > 0 else None


def load(path: Path, data_root: Path, level: str) -> Dataset:
    adata = ad.read_h5ad(path)
    raw = adata.uns.get("manifest")
    if raw is None:
        raise DatasetError(f"{path} has no uns['manifest']: not a cell-positions output")
    manifest = json.loads(raw if isinstance(raw, str) else raw.decode())
    files = {f["role"]: f["path"] for f in manifest["source_files"]}
    try:
        tax = Taxonomy.from_files(data_root / files["taxonomy_membership"], data_root / files["taxonomy_terms"])
    except (KeyError, OSError) as exc:
        raise DatasetError(f"taxonomy tables for {path} not available under {data_root}: {exc}") from exc
    acc = adata.obs["cell_set_accession"].astype(str)
    up = {a: tax.ancestor(a, level) for a in acc.unique()}
    missing = [a for a, v in up.items() if v is None]
    if missing:
        raise DatasetError(f"{len(missing)} accessions have no {level} ancestor (e.g. {missing[:3]}); "
                           f"levels are {tax.levels()}")
    types = acc.map(up).to_numpy(dtype=object)
    ccf = np.asarray(adata.obsm["spatial_ccf"], dtype=float) if "spatial_ccf" in adata.obsm else None
    has = np.isfinite(ccf).all(axis=1) if ccf is not None else np.zeros(adata.n_obs, dtype=bool)
    pi = (adata.obs["parcellation_index"].to_numpy(dtype=float, na_value=np.nan)
          if "parcellation_index" in adata.obs else None)
    conf = adata.obs["confidence"].to_numpy(dtype=float) if "confidence" in adata.obs else None
    return Dataset(path=path, data_root=data_root, manifest=manifest, taxonomy=tax, level=level,
                   types=types, ccf_um=ccf, has_ccf=has,
                   native_um=np.asarray(adata.obsm["spatial"], dtype=float),
                   section=adata.obs["section_id"].astype(str).to_numpy(),
                   parcellation_index=pi, confidence=conf)
