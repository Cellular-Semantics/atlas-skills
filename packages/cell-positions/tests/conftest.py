"""A small synthetic dataset with the traps of the real ones built in.

- A 40 x 24 x 32 annotation volume at 25 µm, axes (AP, DV, ML), painted inside
  a 2-voxel unpainted border, with labels that differ along AP and ML so a
  swapped axis lands on the wrong label.
- A taxonomy whose cluster aliases are not the cluster numbers (alias 106 is
  cluster 0001), as in the WMB taxonomy.
- 39-digit cell IDs, which a numeric read corrupts.
- Coordinates in mm.
- A second CCF file (Zhuang-like): columns in (ML, DV, AP) order under neutral
  names, rows shuffled, 10% of cells absent.
"""

from __future__ import annotations

import json
from pathlib import Path

import nibabel as nib
import numpy as np
import pandas as pd
import pytest

SHAPE = (40, 24, 32)
RES = 25.0
N_CELLS = 2400
N_CLUSTERS = 6


def label_volume() -> np.ndarray:
    ap, dv, ml = np.indices(SHAPE)
    labels = 10 + (ap // 10) * 4 + (ml // 8)
    border = (ap < 2) | (ap >= SHAPE[0] - 2) | (dv < 2) | (dv >= SHAPE[1] - 2) | (ml < 2) | (ml >= SHAPE[2] - 2)
    labels[border] = 0
    return labels.astype(np.uint16)


def write_taxonomy(root: Path) -> None:
    tdir = root / "taxonomy"
    tdir.mkdir(parents=True)
    terms, members = [], []
    terms.append({"label": "TX_CLAS_01", "name": "01 Class", "cluster_annotation_term_set_label": "TX_CLAS",
                  "parent_term_label": "", "cluster_annotation_term_set_name": "class"})
    terms.append({"label": "TX_SUBC_001", "name": "001 Subclass", "cluster_annotation_term_set_label": "TX_SUBC",
                  "parent_term_label": "TX_CLAS_01", "cluster_annotation_term_set_name": "subclass"})
    for s in range(1, 4):
        terms.append({"label": f"TX_SUPT_{s:04d}", "name": f"{s:04d} Supertype_{s}",
                      "cluster_annotation_term_set_label": "TX_SUPT", "parent_term_label": "TX_SUBC_001",
                      "cluster_annotation_term_set_name": "supertype"})
    for k in range(1, N_CLUSTERS + 1):
        sup = (k + 1) // 2
        alias = 107 - k  # 106, 105, ...: never the cluster number
        terms.append({"label": f"TX_CLUS_{k:04d}", "name": f"{k:04d} Cluster_{k}",
                      "cluster_annotation_term_set_label": "TX_CLUS", "parent_term_label": f"TX_SUPT_{sup:04d}",
                      "cluster_annotation_term_set_name": "cluster"})
        for label, name, level in [("TX_CLAS_01", "01 Class", "class"), ("TX_SUBC_001", "001 Subclass", "subclass"),
                                   (f"TX_SUPT_{sup:04d}", f"{sup:04d} Supertype_{sup}", "supertype"),
                                   (f"TX_CLUS_{k:04d}", f"{k:04d} Cluster_{k}", "cluster")]:
            members.append({"cluster_annotation_term_label": label, "cluster_annotation_term_set_label": label[:7],
                            "cluster_alias": alias, "cluster_annotation_term_name": name,
                            "cluster_annotation_term_set_name": level})
    pd.DataFrame(terms).to_csv(tdir / "terms.csv", index=False)
    pd.DataFrame(members).to_csv(tdir / "membership.csv", index=False)


def write_cells(root: Path, seed: int = 0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    labels = label_volume()
    # Each cluster occupies its own AP band, so split-half recovery is high.
    cluster = rng.integers(1, N_CLUSTERS + 1, N_CELLS)
    band = 2 + (cluster - 1) * 6
    ap_i = band + rng.integers(0, 6, N_CELLS)
    dv_i = rng.integers(2, SHAPE[1] - 2, N_CELLS)
    ml_i = rng.integers(2, SHAPE[2] - 2, N_CELLS)
    jitter = rng.uniform(-8, 8, (N_CELLS, 3))
    ccf_um = np.column_stack([ap_i, dv_i, ml_i]) * RES + jitter
    section = rng.integers(0, 4, N_CELLS)
    ids = [str(10**38 + int(v)) for v in rng.choice(10**12, N_CELLS, replace=False)]
    df = pd.DataFrame({
        "cell_label": ids,
        "brain_section_label": [f"S.{s:03d}" for s in section],
        "donor_label": "D1",
        "cluster_alias": 107 - cluster,
        "cluster": [f"{k:04d} Cluster_{k}" for k in cluster],
        "supertype": [f"{(k + 1) // 2:04d} Supertype_{(k + 1) // 2}" for k in cluster],
        "x_section": rng.uniform(0.5, 8.0, N_CELLS),
        "y_section": rng.uniform(0.5, 6.0, N_CELLS),
        "z_section": 1.0 + 0.2 * section,
        "x_ccf": ccf_um[:, 0] / 1000, "y_ccf": ccf_um[:, 1] / 1000, "z_ccf": ccf_um[:, 2] / 1000,
        "parcellation_index": labels[ap_i, dv_i, ml_i],
        "score": rng.uniform(0.5, 1.0, N_CELLS),
        "qc_pass": rng.random(N_CELLS) > 0.1,
    })
    df.to_csv(root / "cells.csv", index=False)
    # Zhuang-like CCF file: other axis order, other row order, some cells missing.
    keep = rng.random(N_CELLS) > 0.1
    ccf = pd.DataFrame({"cell_label": df["cell_label"], "a": df["z_ccf"], "b": df["y_ccf"], "c": df["x_ccf"],
                        "parcellation_index": df["parcellation_index"]})[keep]
    ccf.sample(frac=1.0, random_state=1).to_csv(root / "ccf.csv", index=False)
    return df


def base_spec() -> dict:
    return {
        "spec_version": "0.1",
        "dataset": {"id": "synthetic", "title": "Synthetic test dataset", "doi": None,
                    "species": "NCBITaxon:10090", "taxonomy_id": "TX"},
        "sources": {"cells": {"path": "cells.csv"}},
        "cell_id": {"source": "cells", "column": "cell_label"},
        "specimen_id": {"source": "cells", "column": "donor_label"},
        "section_id": {"source": "cells", "column": "brain_section_label"},
        "spatial": {"source": "cells", "columns": ["x_section", "y_section"], "unit": "mm"},
        "section_z": {"source": "cells", "column": "z_section", "unit": "mm"},
        "spatial_ccf": {"source": "cells", "columns": ["x_ccf", "y_ccf", "z_ccf"], "unit": "mm"},
        "parcellation_index": {"source": "cells", "column": "parcellation_index"},
        "confidence": {"source": "cells", "column": "score"},
        "accession": {"source": "cells", "method": "alias_membership", "column": "cluster_alias", "level": "cluster",
                      "cross_check": {"method": "label_prefix", "column": "cluster"}},
        "type_columns": ["cluster", "supertype"],
        "extra_obs": [{"source": "cells", "column": "qc_pass", "name": "qc_pass"}],
        "taxonomy": {"membership": {"path": "taxonomy/membership.csv"}, "terms": {"path": "taxonomy/terms.csv"}},
        "ccf": {"version": "Synthetic-CCF", "annotation_volume": {"path": "annotation.nii.gz", "resolution_um": RES},
                "parcellation_terms": {"release": "test", "parcellation": "parcellation.csv"}},
        "assumptions": [{"about": "units", "statement": "mm", "evidence": "constructed", "status": "confirmed"}],
    }


def joined_spec() -> dict:
    spec = base_spec()
    spec["dataset"]["id"] = "synthetic-joined"
    spec["sources"]["ccf"] = {"path": "ccf.csv", "join_on": {"primary_column": "cell_label", "column": "cell_label"}}
    spec["spatial_ccf"] = {"source": "ccf", "columns": ["c", "b", "a"], "unit": "mm"}
    spec["parcellation_index"] = {"source": "ccf", "column": "parcellation_index"}
    return spec


def write_ccf_terms(root: Path) -> None:
    """CCF term tables for the synthetic volume: each label 10..25 is a structure
    S<i> (MBA:<1000+i>); structures with the same AP block share a division
    D<block> (MBA:<2000+block>), which the volume never paints directly."""
    d = root / "metadata/Allen-CCF-2020/test"
    d.mkdir(parents=True)
    terms = [{"label": "T-brain", "acronym": "brain", "identifier": "MBA:997"}]
    members = []
    for i in range(10, 26):
        block = (i - 10) // 4
        terms.append({"label": f"T-S{i}", "acronym": f"S{i}", "identifier": f"MBA:{1000 + i}"})
        for level, lab in (("organ", "T-brain"), ("division", f"T-D{block}"), ("structure", f"T-S{i}"),
                           ("substructure", f"T-S{i}")):
            members.append({"parcellation_index": i, "parcellation_term_label": lab, "parcellation_term_set_name": level})
    for block in range(4):
        terms.append({"label": f"T-D{block}", "acronym": f"D{block}", "identifier": f"MBA:{2000 + block}"})
    pd.DataFrame(terms).to_csv(d / "parcellation_term.csv", index=False)
    pd.DataFrame(members).to_csv(d / "parcellation_to_parcellation_term_membership.csv", index=False)


@pytest.fixture
def data_root(tmp_path: Path) -> Path:
    root = tmp_path / "data"
    root.mkdir()
    nib.save(nib.Nifti1Image(label_volume(), np.eye(4)), root / "annotation.nii.gz")
    pd.DataFrame({"label": [f"P-{v}" for v in range(0, 30)], "parcellation_index": range(0, 30)}).to_csv(
        root / "parcellation.csv", index=False)
    write_taxonomy(root)
    write_cells(root)
    write_ccf_terms(root)
    return root


@pytest.fixture
def write_spec(tmp_path: Path):
    def _write(spec: dict, name: str = "spec.json") -> Path:
        d = tmp_path / "datasets" / spec["dataset"]["id"]
        d.mkdir(parents=True, exist_ok=True)
        p = d / name
        p.write_text(json.dumps(spec))
        return p
    return _write
