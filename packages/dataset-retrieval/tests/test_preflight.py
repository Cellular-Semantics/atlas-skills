"""Preflight: memory and disk estimates from metadata, ported from evidencell."""

from __future__ import annotations

import anndata as ad
import numpy as np
import pytest
import scipy.sparse as sp

from conftest import write_mtx_bundle
from dataset_retrieval.common import Blocker
from dataset_retrieval.preflight import (
    check_resources,
    estimate_sparse_memory_gb,
    h5ad_shape,
)


def _h5ad(path, n_cells=50, n_genes=100):
    X = sp.random(n_cells, n_genes, density=0.1, format="csr", dtype=np.float32)
    a = ad.AnnData(X=X)
    a.obs_names = [f"cell_{i}" for i in range(n_cells)]
    a.var_names = [f"gene_{i}" for i in range(n_genes)]
    a.write_h5ad(path, compression="gzip")
    return path


def test_estimate_formula():
    assert estimate_sparse_memory_gb(100_000, 30_000) == pytest.approx(
        100_000 * 30_000 * 0.10 * 12 * 1.5 / 1024**3
    )


def test_h5ad_shape_without_loading(tmp_path):
    p = _h5ad(tmp_path / "t.h5ad", 50, 100)
    r = check_resources(p, tmp_path)
    assert (r.n_cells, r.n_genes) == (50, 100)
    assert r.method == "h5ad_shape"
    assert r.est_memory_gb > 0 and r.available_memory_gb > 0
    assert r.fits_memory is True
    assert r.free_disk_gb > 0
    assert r.file_size_gb is not None and r.file_size_gb > 0


def test_h5ad_raw_only_shape(tmp_path):
    p = tmp_path / "raw.h5ad"
    a = ad.AnnData(X=sp.random(30, 80, density=0.1, format="csr", dtype=np.float32))
    a.raw = a.copy()
    a.write_h5ad(p)
    assert h5ad_shape(p) == (30, 80)


def test_mtx_bundle_counts_lines(tmp_path):
    d = tmp_path / "b"
    d.mkdir()
    (d / "barcodes.tsv").write_text("\n".join(f"B{i}" for i in range(200)) + "\n")
    (d / "features.tsv").write_text("\n".join(f"G{i}\tG{i}\tGE" for i in range(500)) + "\n")
    (d / "matrix.mtx").write_text("%%MatrixMarket\n")
    r = check_resources(d, tmp_path)
    assert (r.n_cells, r.n_genes, r.method) == (200, 500, "mtx_line_count")


def test_mtx_bundle_gz_genes_tsv(tmp_path, cnt):
    d = write_mtx_bundle(tmp_path / "g", cnt, features="genes", gz=True)
    r = check_resources(d, tmp_path)
    assert r.n_cells == cnt.shape[0] and r.n_genes == cnt.shape[1]


def test_tenx_h5_shape(tenx_h5_v3, cnt, tmp_path):
    r = check_resources(tenx_h5_v3, tmp_path)
    assert (r.n_cells, r.n_genes) == cnt.shape
    assert r.method == "10x_h5_shape"


@pytest.mark.parametrize(
    ("name", "factor"), [("a.rds", 10), ("a.robj", 10), ("a.loom", 3), ("a.csv", 5)]
)
def test_size_heuristics(tmp_path, name, factor):
    p = tmp_path / name
    p.write_bytes(b"\0" * 1024 * 1024)
    r = check_resources(p, tmp_path)
    assert r.method == "file_size_heuristic"
    assert r.n_cells is None and r.n_genes is None
    assert r.est_memory_gb == pytest.approx(1 / 1024 * factor)


def test_does_not_fit_is_reported_not_raised(tmp_path, monkeypatch):
    p = _h5ad(tmp_path / "t.h5ad")
    monkeypatch.setattr("dataset_retrieval.preflight.available_memory_gb", lambda: 1e-9)
    r = check_resources(p, tmp_path)
    assert r.fits_memory is False
    assert any("RAM" in n for n in r.notes)


def test_missing_file_blocks(tmp_path):
    with pytest.raises(Blocker) as e:
        check_resources(tmp_path / "nope.h5ad")
    assert e.value.code == "unreadable_input"


def test_corrupt_h5ad_blocks(tmp_path):
    p = tmp_path / "bad.h5ad"
    p.write_bytes(b"not hdf5")
    with pytest.raises(Blocker):
        check_resources(p)
