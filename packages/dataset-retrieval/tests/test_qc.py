"""QC: counts vs normalised vs scaled, raw.X handling, gene id and species guesses."""

from __future__ import annotations

import numpy as np
import pytest
import scipy.sparse as sp

from conftest import ENS, GENES, make_adata
from dataset_retrieval import qc
from dataset_retrieval.common import Blocker


def _write(tmp_path, a, name="a.h5ad"):
    p = tmp_path / name
    a.write_h5ad(p)
    return p


def _counts(n=40, g=30, seed=0):
    rng = np.random.default_rng(seed)
    c = rng.negative_binomial(2, 0.3, size=(n, g)).astype(np.float32)
    c[:, 0] += 1
    return c


@pytest.mark.parametrize("sparse", [True, False])
def test_counts(tmp_path, sparse):
    c = _counts()
    a = make_adata(sp.csr_matrix(c) if sparse else c)
    r = qc.qc_h5ad(_write(tmp_path, a))
    assert r["X"]["kind"] == "counts" and r["X"]["all_integer"] and r["X"]["non_negative"]
    assert r["X"]["sparse"] is sparse
    assert r["usable_counts"] == "X" and r["raw_X"] is None
    assert (r["n_cells"], r["n_genes"]) == c.shape
    assert r["X"]["row_sum_median"] > 0 and len(r["X"]["row_sum_iqr"]) == 2


def test_integer_dtype_counts(tmp_path):
    a = make_adata(sp.csr_matrix(_counts().astype(np.int32)))
    r = qc.qc_h5ad(_write(tmp_path, a))
    assert r["X"]["kind"] == "counts" and "int32" in r["X"]["dtype"]


@pytest.mark.parametrize("target", [1e4, 1e6])
def test_normalised_total_cpm_tpm(tmp_path, target):
    c = _counts() + np.random.default_rng(1).random((40, 30)).astype(np.float32)
    x = c / c.sum(1, keepdims=True) * target
    r = qc.qc_h5ad(_write(tmp_path, make_adata(x.astype(np.float32))))
    assert r["X"]["kind"] == "normalised_total"
    assert r["usable_counts"] is None
    assert any("no matrix looks like raw counts" in w for w in r["warnings"])


def test_log1p(tmp_path):
    c = _counts()
    x = np.log1p(c / c.sum(1, keepdims=True) * 1e4).astype(np.float32)
    r = qc.qc_h5ad(_write(tmp_path, make_adata(sp.csr_matrix(x))))
    assert r["X"]["kind"] == "log_normalised" and r["X"]["max"] < 20
    assert r["usable_counts"] is None


def test_scaled_has_negatives(tmp_path):
    x = _counts()
    x = ((x - x.mean(0)) / (x.std(0) + 1e-6)).astype(np.float32)
    r = qc.qc_h5ad(_write(tmp_path, make_adata(x)))
    assert r["X"]["kind"] == "scaled" and r["X"]["non_negative"] is False


def test_raw_counts_with_normalised_x(tmp_path):
    c = _counts()
    a = make_adata(sp.csr_matrix(c))
    a.raw = a.copy()
    a.X = sp.csr_matrix(np.log1p(c / c.sum(1, keepdims=True) * 1e4).astype(np.float32))
    r = qc.qc_h5ad(_write(tmp_path, a))
    assert r["X"]["kind"] == "log_normalised"
    assert r["raw_X"]["kind"] == "counts"
    assert r["usable_counts"] == "raw.X"
    assert any("counts are in raw.X" in w for w in r["warnings"])


def test_row_sampling_caps_at_1000(tmp_path):
    a = make_adata(sp.csr_matrix(_counts(n=2500, g=10)))
    r = qc.qc_h5ad(_write(tmp_path, a))
    assert r["X"]["sampled_rows"] <= 1000 and r["n_cells"] == 2500


def test_csc_matrix(tmp_path):
    a = make_adata(sp.csc_matrix(_counts()))
    r = qc.qc_h5ad(_write(tmp_path, a))
    assert r["X"]["kind"] == "counts"


def test_obs_columns_listed_without_values(tmp_path):
    a = make_adata(_counts())
    a.obs["cell_type"] = "secret-label"
    r = qc.qc_h5ad(_write(tmp_path, a))
    assert r["obs_columns"] == ["cell_type"]
    assert "secret-label" not in str(r)


def test_ensembl_mouse_and_human():
    m = qc.classify_gene_ids(ENS)
    assert m["gene_id_type"] == "ensembl" and m["species_guess"] == "mouse"
    assert "ENS" in m["basis"] or "ensembl" in m["basis"]
    h = qc.classify_gene_ids([f"ENSG{i:011d}" for i in range(20)])
    assert h["species_guess"] == "human"
    h2 = qc.classify_gene_ids([f"ENSG{i:011d}.{i % 5}" for i in range(20)])
    assert h2["gene_id_type"] == "ensembl"


@pytest.mark.parametrize(
    ("prefix", "species"),
    [
        ("ENSMMUG", "macaque"),
        ("ENSRNOG", "rat"),
        ("ENSDARG", "zebrafish"),
        ("ENSMFAG", "cynomolgus_macaque"),
    ],
)
def test_other_ensembl_species(prefix, species):
    names = [f"{prefix}{i:011d}" for i in range(10)]
    assert qc.classify_gene_ids(names)["species_guess"] == species


def test_symbols_by_case():
    human = qc.classify_gene_ids(["ACTB", "GAPDH", "SOX10", "MBP", "NRXN1", "RBFOX3", "GAD1"])
    assert human["gene_id_type"] == "symbol" and human["species_guess"] == "human_or_primate"
    assert "ALLCAPS" in human["basis"]
    mouse = qc.classify_gene_ids(["Actb", "Gapdh", "Sox10", "Mbp", "Nrxn1", "Rbfox3", "Gad1"])
    assert mouse["species_guess"] == "mouse_or_rat" and "Capitalised" in mouse["basis"]


def test_mixed_and_entrez():
    mixed = qc.classify_gene_ids(ENS[:4] + GENES[:4])
    assert mixed["gene_id_type"] == "mixed"
    assert qc.classify_gene_ids(["1", "2", "100", "7157"])["gene_id_type"] == "entrez"
    assert qc.classify_gene_ids([])["gene_id_type"] == "unknown"


def test_duplicate_var_names_counted(tmp_path):
    a = make_adata(_counts(g=4), var_names=["A", "A", "B", "C"])
    r = qc.qc_h5ad(_write(tmp_path, a))
    assert r["var"]["duplicate_var_names"] == 1
    assert any("duplicate" in w for w in r["warnings"])


def test_core_functions_reusable():
    c = _counts()
    rep = qc.matrix_report_from_array(sp.csr_matrix(c))
    assert rep["kind"] == "counts"
    assert qc.classify({**rep, "non_negative": False}) == "scaled"


def test_not_h5ad_blocks(tmp_path):
    p = tmp_path / "x.h5ad"
    p.write_bytes(b"junk")
    with pytest.raises(Blocker):
        qc.qc_h5ad(p)
    with pytest.raises(Blocker):
        qc.qc_h5ad(tmp_path / "missing.h5ad")
