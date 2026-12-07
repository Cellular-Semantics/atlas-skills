"""Tiny synthetic datasets for the loader, QC and preflight tests."""

from __future__ import annotations

import gzip
from pathlib import Path

import anndata as ad
import h5py
import numpy as np
import pandas as pd
import pytest
import scipy.io
import scipy.sparse as sp

FIXTURES = Path(__file__).parent / "fixtures"

N_CELLS = 12
N_GENES = 8
GENES = [f"Gene{i}" for i in range(N_GENES)]
ENS = [f"ENSMUSG{i:011d}" for i in range(1, N_GENES + 1)]


def barcodes(prefix: str = "", n: int = N_CELLS) -> list[str]:
    """Realistic 10x barcodes: 16 bases plus -1, deterministic and unique."""
    rng = np.random.default_rng(123)
    out: list[str] = []
    while len(out) < n:
        b = "".join(rng.choice(list("ACGT"), 16)) + "-1"
        if b not in out:
            out.append(b)
    return [f"{prefix}{b}" for b in out]


def counts(seed: int = 0, n_cells: int = N_CELLS, n_genes: int = N_GENES) -> np.ndarray:
    rng = np.random.default_rng(seed)
    c = rng.poisson(3, size=(n_cells, n_genes))
    c[:, 0] += 1  # no all-zero first gene
    c[0, :] += 1
    return c.astype(np.int64)


@pytest.fixture
def cnt() -> np.ndarray:
    return counts()


def _write(path: Path, text: str) -> Path:
    if path.suffix == ".gz":
        with gzip.open(path, "wt") as fh:
            fh.write(text)
    else:
        path.write_text(text)
    return path


def write_mtx_bundle(
    d: Path,
    mat: np.ndarray,
    prefix: str = "",
    features: str = "genes",
    gz: bool = False,
    bcs: list[str] | None = None,
    names: list[str] | None = None,
) -> Path:
    """Write a 10x-style bundle (genes x cells in the mtx). `features` is genes or features."""
    d.mkdir(parents=True, exist_ok=True)
    bcs = bcs or barcodes(n=mat.shape[0])
    names = names or GENES[: mat.shape[1]]
    ext = ".gz" if gz else ""
    m = d / f"{prefix}matrix.mtx"
    scipy.io.mmwrite(str(m), sp.coo_matrix(mat.T), field="integer")
    if gz:
        raw = m.read_bytes()
        m.unlink()
        m = d / f"{prefix}matrix.mtx.gz"
        with gzip.open(m, "wb") as fh:
            fh.write(raw)
    _write(d / f"{prefix}barcodes.tsv{ext}", "\n".join(bcs) + "\n")
    if features == "genes":
        rows = [f"ENS{i:05d}\t{n}" for i, n in enumerate(names)]
        _write(d / f"{prefix}genes.tsv{ext}", "\n".join(rows) + "\n")
    else:
        rows = [f"ENS{i:05d}\t{n}\tGene Expression" for i, n in enumerate(names)]
        _write(d / f"{prefix}features.tsv{ext}", "\n".join(rows) + "\n")
    return d


@pytest.fixture
def mtx_genes2(tmp_path, cnt):
    return write_mtx_bundle(tmp_path / "mtx2", cnt, features="genes")


@pytest.fixture
def mtx_features3_gz(tmp_path, cnt):
    return write_mtx_bundle(tmp_path / "mtx3", cnt, features="features", gz=True)


@pytest.fixture
def tenx_h5_v3(tmp_path, cnt) -> Path:
    path = tmp_path / "filtered_feature_bc_matrix.h5"
    csc = sp.csc_matrix(cnt.T)
    with h5py.File(path, "w") as f:
        g = f.create_group("matrix")
        g.create_dataset("data", data=csc.data)
        g.create_dataset("indices", data=csc.indices)
        g.create_dataset("indptr", data=csc.indptr)
        g.create_dataset("shape", data=np.array(csc.shape))
        g.create_dataset("barcodes", data=np.array(barcodes(), dtype="S"))
        ft = g.create_group("features")
        ft.create_dataset(
            "id", data=np.array([f"ENS{i:05d}" for i in range(N_GENES)], dtype="S")
        )
        ft.create_dataset("name", data=np.array(GENES, dtype="S"))
        ft.create_dataset(
            "feature_type", data=np.array(["Gene Expression"] * N_GENES, dtype="S")
        )
    return path


def write_dense(path: Path, mat: np.ndarray, genes_in_rows: bool, sep: str = ",") -> Path:
    cells, genes = barcodes(n=mat.shape[0]), GENES[: mat.shape[1]]
    df = pd.DataFrame(mat.T if genes_in_rows else mat)
    df.index = genes if genes_in_rows else cells
    df.columns = cells if genes_in_rows else genes
    df.to_csv(path, sep=sep, compression="gzip" if path.suffix == ".gz" else None)
    return path


@pytest.fixture
def dense_genes_rows(tmp_path, cnt):
    return write_dense(tmp_path / "rows.csv", cnt, True)


@pytest.fixture
def dense_genes_cols(tmp_path, cnt):
    return write_dense(tmp_path / "cols.csv", cnt, False)


def make_adata(X, var_names=None, obs_names=None) -> ad.AnnData:
    a = ad.AnnData(X=X)
    a.obs_names = obs_names or [f"c{i}" for i in range(a.n_obs)]
    a.var_names = var_names or [f"Gene{i}" for i in range(a.n_vars)]
    return a


def read_text_fixture(name: str) -> str:
    return (FIXTURES / name).read_text()


@pytest.fixture(autouse=True)
def _isolated_cache(tmp_path, monkeypatch):
    """`list-files` logs every listing it prints: never into the developer's ~/.cache."""
    monkeypatch.setenv("DATASET_RETRIEVAL_CACHE", str(tmp_path / "cache"))
