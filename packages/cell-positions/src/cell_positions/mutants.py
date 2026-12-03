"""Known-bad variants of a good output: the validator's error classes.

Each mutant is one way a conversion goes wrong while the file still looks fine,
with the check that must catch it. The unit tests run them on synthetic data;
``evals/cell-positions/catch_rate.py`` runs them on the real conversions and
records recall per class. A class whose ``catcher`` is ``qc.self_recovery`` is
one the validator cannot see (every label is a valid accession, just on the
wrong cells); only the split-half QC drops.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass

import anndata as ad
import numpy as np
import pandas as pd


@dataclass(frozen=True)
class Mutant:
    name: str
    apply: Callable[[ad.AnnData], ad.AnnData | None]
    catcher: str  # the check id that must fail (or, for qc.self_recovery, drop)


def _swap(a):
    a.obsm["spatial_ccf"] = a.obsm["spatial_ccf"][:, [2, 1, 0]]


def _ccf_mm(a):
    a.obsm["spatial_ccf"] = a.obsm["spatial_ccf"] / 1000


def _section_as_ccf(a):
    z = a.obs["section_z_um"].to_numpy() if "section_z_um" in a.obs else np.zeros(a.n_obs)
    a.obsm["spatial_ccf"] = np.column_stack([a.obsm["spatial"], z])


def _native_mm(a):
    a.obsm["spatial"] = a.obsm["spatial"] / 1000


def _reset_index(a):
    a.obs = a.obs.reset_index(drop=True)
    a.obs.index = a.obs.index.astype(str)


def _rename_index(a):
    a.obs.index.name = "cell_label"


def _accession_out_of_range(a):
    acc = a.obs["cell_set_accession"].astype(str).to_numpy().copy()
    acc[0] = re.sub(r"\d+$", lambda m: "9" * len(m.group()), acc[0])
    a.obs["cell_set_accession"] = pd.Categorical(acc)


def _accession_level(a):
    acc = a.obs["cell_set_accession"].astype(str).str.replace("_CLUS_", "_SUPT_", regex=False)
    a.obs["cell_set_accession"] = pd.Categorical(acc)


def _drop_attrs(a):
    del a.uns["spatialdata_attrs"]


def _drop_type(a):
    return a[a.obs["cell_set_accession"] != a.obs["cell_set_accession"].iloc[0]].copy()


def _placeholder(a):
    has = np.flatnonzero(np.isfinite(a.obsm["spatial_ccf"]).all(axis=1))[:3]
    a.obsm["spatial_ccf"][has] = 0.0


def _nan_without_flag(a):
    has = np.flatnonzero(np.isfinite(a.obsm["spatial_ccf"]).all(axis=1))[:3]
    a.obsm["spatial_ccf"][has] = np.nan


def _manifest_edit(fn):
    def apply(a):
        m = json.loads(a.uns["manifest"])
        fn(m)
        a.uns["manifest"] = json.dumps(m)
    return apply


def _type_filter(m):
    m["filters_applied"].append({"source": "cells", "column": m["accession"]["column"], "op": "ne",
                                 "value": 1, "n_removed": 0})


def _unresolved(m):
    m["assumptions"].append({"about": "units", "statement": "?", "evidence": "?", "status": "unresolved"})


def _no_manifest(a):
    del a.uns["manifest"]


def _labels_shuffled(a):
    rng = np.random.default_rng(0)
    acc = a.obs["cell_set_accession"].to_numpy().copy()
    rng.shuffle(acc)
    a.obs["cell_set_accession"] = pd.Categorical(acc)


MUTANTS = [
    Mutant("swapped AP/ML", _swap, "ccf.roundtrip"),
    Mutant("CCF left in mm", _ccf_mm, "ccf.roundtrip"),
    Mutant("section coordinates as CCF", _section_as_ccf, "ccf.roundtrip"),
    Mutant("native left in mm", _native_mm, "obsm.spatial"),
    Mutant("cell_id replaced by row number", _reset_index, "obs.cell_id"),
    Mutant("cell_id renamed", _rename_index, "obs.cell_id"),
    Mutant("accession out of range", _accession_out_of_range, "taxonomy.resolve"),
    Mutant("accession at the wrong level", _accession_level, "taxonomy.resolve"),
    Mutant("spatialdata attrs dropped", _drop_attrs, "spatialdata.attrs"),
    Mutant("a type dropped after conversion", _drop_type, "manifest.consistent"),
    Mutant("origin placeholder kept", _placeholder, "ccf.placeholder"),
    Mutant("NaN CCF without has_ccf", _nan_without_flag, "obsm.spatial_ccf"),
    Mutant("type-specific filter", _manifest_edit(_type_filter), "manifest.consistent"),
    Mutant("unresolved assumption", _manifest_edit(_unresolved), "manifest.consistent"),
    Mutant("manifest missing", _no_manifest, "manifest.schema"),
    Mutant("valid labels on the wrong cells", _labels_shuffled, "qc.self_recovery"),
]


def mutate(adata: ad.AnnData, mutant: Mutant) -> ad.AnnData:
    a = adata.copy()
    return mutant.apply(a) or a
