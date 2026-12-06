"""Shared paths and loaders for the thalamus co-location analyses."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from cell_positions import scoring

ROOT = Path(__file__).resolve().parents[2]
DATA_ROOT = ROOT / "datasets" / "data"
OUT = Path(__file__).resolve().parent / "results"
DATASETS = {"yao2023-wmb-merfish": "Yao 2023 (MERFISH, WMB)", "zhuang-abca-1": "Zhuang ABCA-1"}
REGION = "TH"


def h5ad(dataset: str) -> Path:
    return DATA_ROOT / "converted" / f"{dataset}.h5ad"


def load(dataset: str, level: str):
    return scoring.load_dataset(h5ad(dataset), DATA_ROOT, level)


def calibration(dataset: str, level: str) -> dict | None:
    p = ROOT / "datasets" / dataset / "colocation" / f"calibration.{level}.json"
    return json.loads(p.read_text()) if p.exists() else None


def profile(ds, level: str):
    """The default profile: the one the committed calibrations were made with."""
    return scoring.profile_for(ds, level)


def is_neuronal(label: str) -> bool:
    """WMB type names end in the class tag: Glut, Gaba, Dopa ... or NN for non-neuronal."""
    return not label.rsplit(" ", 1)[-1].startswith("NN")


def write(name: str, doc) -> Path:
    OUT.mkdir(parents=True, exist_ok=True)
    p = OUT / name
    p.write_text(json.dumps(doc, default=scoring._json_default, separators=(",", ":")))
    return p


def read(name: str):
    return json.loads((OUT / name).read_text())


def structure_counts(ds, prof, structures: list[str]) -> tuple[np.ndarray, np.ndarray]:
    """(types, counts[type, structure]) over CCF cells painted in ``structures``."""
    terms = scoring._terms(ds)
    has = ds.has_ccf & np.isfinite(ds.parcellation_index)
    names = terms.names_at(ds.parcellation_index[has], prof.region_level)
    types = ds.types[has].astype(str)
    keep = np.isin(names, structures)
    tnames, tcode = np.unique(types[keep], return_inverse=True)
    col = {s: i for i, s in enumerate(structures)}
    scode = np.fromiter((col[s] for s in names[keep]), dtype=np.int64, count=int(keep.sum()))
    counts = np.zeros((len(tnames), len(structures)), dtype=np.int64)
    np.add.at(counts, (tcode, scode), 1)
    return tnames, counts
