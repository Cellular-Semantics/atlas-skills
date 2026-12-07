"""Loaders on tiny synthetic inputs, one per format the portals hand out."""

from __future__ import annotations

import anndata as ad
import numpy as np
import pandas as pd
import pytest
import scipy.sparse as sp

from conftest import GENES, barcodes, counts, make_adata, write_dense, write_mtx_bundle
from dataset_retrieval import loaders
from dataset_retrieval.common import Blocker


def _read(out):
    return ad.read_h5ad(out)


def _dense(a):
    return a.X.toarray() if sp.issparse(a.X) else np.asarray(a.X)


def test_mtx_genes_tsv_two_columns(tmp_path, mtx_genes2, cnt):
    res = loaders.load([mtx_genes2], tmp_path / "o.h5ad")
    a = _read(res["out"])
    assert res["format"] == "mtx" and (res["n_cells"], res["n_genes"]) == cnt.shape
    assert list(a.var_names) == GENES
    assert a.var["gene_ids"].iloc[0] == "ENS00000"
    np.testing.assert_array_equal(_dense(a), cnt)
    assert "sample" not in a.obs


def test_mtx_features_tsv_three_columns_gz(tmp_path, mtx_features3_gz, cnt):
    res = loaders.load([mtx_features3_gz], tmp_path / "o.h5ad")
    a = _read(res["out"])
    assert list(a.var["feature_types"].unique()) == ["Gene Expression"]
    assert list(a.var_names) == GENES
    np.testing.assert_array_equal(_dense(a), cnt)


def test_mtx_given_as_three_files(tmp_path, mtx_features3_gz, cnt):
    files = sorted(mtx_features3_gz.iterdir())
    res = loaders.load(files, tmp_path / "o.h5ad")
    assert res["n_cells"] == cnt.shape[0]


def test_mtx_cells_by_genes_orientation_detected(tmp_path, cnt):
    d = tmp_path / "t"
    write_mtx_bundle(d, cnt)
    # rewrite the mtx as cells x genes
    import scipy.io

    scipy.io.mmwrite(str(d / "matrix.mtx"), sp.coo_matrix(cnt), field="integer")
    a = _read(loaders.load([d], tmp_path / "o.h5ad")["out"])
    np.testing.assert_array_equal(_dense(a), cnt)


def test_mtx_duplicate_gene_names_made_unique(tmp_path, cnt):
    names = ["A", "A", *GENES[2:]]
    d = write_mtx_bundle(tmp_path / "d", cnt, names=names)
    res = loaders.load([d], tmp_path / "o.h5ad")
    assert _read(res["out"]).var_names.is_unique
    assert any("duplicate" in n for n in res["notes"])


def test_mtx_shape_mismatch_blocks(tmp_path, cnt):
    d = write_mtx_bundle(tmp_path / "d", cnt)
    (d / "barcodes.tsv").write_text("only\none\n")
    with pytest.raises(Blocker) as e:
        loaders.load([d], tmp_path / "o.h5ad")
    assert e.value.code == "shape_mismatch"


def test_tenx_h5_v3(tmp_path, tenx_h5_v3, cnt):
    res = loaders.load([tenx_h5_v3], tmp_path / "o.h5ad")
    a = _read(res["out"])
    assert res["format"] == "10x_h5"
    assert list(a.var_names) == GENES and a.var["gene_ids"].iloc[0] == "ENS00000"
    np.testing.assert_array_equal(_dense(a), cnt)


def test_dense_csv_genes_in_rows_auto(tmp_path, dense_genes_rows, cnt):
    res = loaders.load([dense_genes_rows], tmp_path / "o.h5ad")
    a = _read(res["out"])
    assert (a.n_obs, a.n_vars) == cnt.shape
    assert list(a.obs_names) == barcodes()
    np.testing.assert_array_equal(_dense(a), cnt)
    assert any("genes in rows" in n for n in res["notes"])


def test_dense_csv_genes_in_cols_auto(tmp_path, dense_genes_cols, cnt):
    res = loaders.load([dense_genes_cols], tmp_path / "o.h5ad")
    a = _read(res["out"])
    assert list(a.var_names) == GENES
    np.testing.assert_array_equal(_dense(a), cnt)
    assert any("genes in cols" in n for n in res["notes"])


def test_dense_tsv_gz_and_override(tmp_path, cnt):
    p = write_dense(tmp_path / "t.tsv.gz", cnt, True, sep="\t")
    a = _read(loaders.load([p], tmp_path / "o.h5ad", genes_in="rows")["out"])
    np.testing.assert_array_equal(_dense(a), cnt)
    # forcing the wrong orientation transposes: labels become the other axis
    b = _read(loaders.load([p], tmp_path / "o2.h5ad", genes_in="cols")["out"])
    assert (b.n_obs, b.n_vars) == cnt.T.shape


def test_dense_ensembl_rows_win_over_shape(tmp_path):
    # more columns than rows, but the row labels are Ensembl ids
    c = counts(1, n_cells=30, n_genes=5)
    df = pd.DataFrame(c.T, index=[f"ENSG{i:011d}" for i in range(5)], columns=barcodes(n=30))
    p = tmp_path / "e.csv"
    df.to_csv(p)
    res = loaders.load([p], tmp_path / "o.h5ad")
    assert (res["n_cells"], res["n_genes"]) == (30, 5)


def test_decide_orientation_basis():
    axis, basis = loaders.decide_orientation(["Actb", "Gapdh"], barcodes(n=10))
    assert axis == "rows" and "barcode" in basis
    axis, _ = loaders.decide_orientation(barcodes(n=10), ["Actb", "Gapdh"])
    assert axis == "cols"


def test_dense_non_numeric_columns_become_obs(tmp_path, cnt):
    df = pd.DataFrame(cnt, index=barcodes(), columns=GENES)
    df["cluster"] = ["a", "b"] * (len(df) // 2)
    p = tmp_path / "m.csv"
    df.to_csv(p)
    a = _read(loaders.load([p], tmp_path / "o.h5ad", genes_in="cols")["out"])
    assert a.n_vars == len(GENES) and "cluster" in a.obs


def test_multi_sample_merge_prefixes_and_sample_column(tmp_path):
    d = tmp_path / "raw"
    c1, c2 = counts(1), counts(2)
    write_mtx_bundle(d, c1, prefix="GSM100_A_")
    write_mtx_bundle(d, c2, prefix="GSM200_B_")
    res = loaders.load([d], tmp_path / "o.h5ad")
    a = _read(res["out"])
    assert res["mode"] == "merge" and a.n_obs == 24
    assert set(a.obs["sample"]) == {"GSM100", "GSM200"}
    assert a.obs_names.is_unique and a.obs_names[0].startswith("GSM100_")
    np.testing.assert_array_equal(_dense(a[a.obs["sample"] == "GSM200"]), c2)


def test_merge_sample_names_and_gene_intersection(tmp_path):
    d1 = write_mtx_bundle(tmp_path / "s1", counts(1))
    d2 = write_mtx_bundle(tmp_path / "s2", counts(2)[:, :6], names=GENES[:6])
    res = loaders.load([d1, d2], tmp_path / "o.h5ad", sample_names=["ctrl", "treat"])
    a = _read(res["out"])
    assert a.n_vars == 6 and set(a.obs["sample"]) == {"ctrl", "treat"}
    assert res["genes_dropped"]["ctrl"] == 2 and res["genes_dropped"]["treat"] == 0


def test_sample_names_count_mismatch(tmp_path, mtx_genes2):
    with pytest.raises(Blocker) as e:
        loaders.load([mtx_genes2], tmp_path / "o.h5ad", sample_names=["a", "b"])
    assert e.value.code == "sample_names_mismatch"


def test_sum_adds_exon_and_intron(tmp_path):
    ex, intr = counts(1), counts(2)
    d1 = write_mtx_bundle(tmp_path / "ex", ex)
    d2 = write_mtx_bundle(tmp_path / "in", intr)
    res = loaders.load([d1, d2], tmp_path / "o.h5ad", sum_inputs=True)
    a = _read(res["out"])
    assert res["mode"] == "sum"
    np.testing.assert_array_equal(_dense(a), ex + intr)


def test_sum_aligns_on_labels(tmp_path):
    ex, intr = counts(1), counts(2)
    d1 = write_mtx_bundle(tmp_path / "ex", ex)
    # second input has cells reversed and one cell missing
    order = list(range(len(ex)))[::-1][:-1]
    d2 = write_mtx_bundle(tmp_path / "in", intr[order], bcs=[barcodes()[i] for i in order])
    a = _read(loaders.load([d1, d2], tmp_path / "o.h5ad", sum_inputs=True)["out"])
    assert a.n_obs == len(ex) - 1
    for i, name in enumerate(a.obs_names):
        k = barcodes().index(name)
        np.testing.assert_array_equal(_dense(a)[i], ex[k] + intr[k])


def test_sum_needs_two(tmp_path, mtx_genes2):
    with pytest.raises(Blocker) as e:
        loaders.load([mtx_genes2], tmp_path / "o.h5ad", sum_inputs=True)
    assert e.value.code == "sum_needs_two"


def test_metadata_join_on_index_and_key(tmp_path, mtx_genes2, cnt):
    bcs = barcodes()
    meta = pd.DataFrame({"barcode": bcs[:9], "celltype": ["x"] * 9, "score": np.arange(9.0)})
    p = tmp_path / "meta.tsv"
    meta.to_csv(p, sep="\t", index=False)
    res = loaders.load([mtx_genes2], tmp_path / "o.h5ad", metadata=p, metadata_key="barcode")
    assert res["metadata_join"]["cells_matched"] == 9
    assert res["metadata_join"]["cells_unmatched"] == len(bcs) - 9
    a = _read(res["out"])
    assert a.obs["celltype"].isna().sum() == len(bcs) - 9
    # first column as index, gz
    meta.set_index("barcode").to_csv(tmp_path / "m2.csv.gz", compression="gzip")
    res2 = loaders.load([mtx_genes2], tmp_path / "o2.h5ad", metadata=tmp_path / "m2.csv.gz")
    assert res2["metadata_join"]["cells_matched"] == 9


def test_metadata_no_match_noted(tmp_path, mtx_genes2):
    p = tmp_path / "m.csv"
    pd.DataFrame({"id": ["zz"], "v": [1]}).to_csv(p, index=False)
    res = loaders.load([mtx_genes2], tmp_path / "o.h5ad", metadata=p)
    assert res["metadata_join"]["cells_matched"] == 0
    assert any("no metadata rows matched" in n for n in res["notes"])


def test_metadata_bad_key(tmp_path, mtx_genes2):
    p = tmp_path / "m.csv"
    pd.DataFrame({"id": ["zz"]}).to_csv(p, index=False)
    with pytest.raises(Blocker) as e:
        loaders.load([mtx_genes2], tmp_path / "o.h5ad", metadata=p, metadata_key="nope")
    assert e.value.code == "metadata_key_missing"


def test_h5ad_with_raw_roundtrips(tmp_path, cnt):
    a = make_adata(sp.csr_matrix(cnt.astype(np.float32)))
    a.raw = a.copy()
    a.X = a.X / 2
    a.obs["label"] = "t"
    p = tmp_path / "in.h5ad"
    a.write_h5ad(p)
    res = loaders.load([p], tmp_path / "o.h5ad")
    b = _read(res["out"])
    assert b.raw is not None and "label" in b.obs and res["format"] == "h5ad"


def test_loom(tmp_path, cnt):
    import h5py

    p = tmp_path / "t.loom"
    with h5py.File(p, "w") as f:
        f.create_dataset("matrix", data=cnt.T.astype(np.float32))
        f.create_group("layers")
        f.create_group("row_attrs").create_dataset("Gene", data=np.array(GENES, dtype="S"))
        ca = f.create_group("col_attrs")
        ca.create_dataset("CellID", data=np.array(barcodes(), dtype="S"))
        ca.create_dataset("Cluster", data=np.arange(len(cnt)))
    a = _read(loaders.load([p], tmp_path / "o.h5ad")["out"])
    assert list(a.var_names) == GENES and list(a.obs_names) == barcodes()
    assert "Cluster" in a.obs
    np.testing.assert_array_equal(_dense(a), cnt)


def test_rds_without_rscript_blocks(tmp_path, monkeypatch):
    p = tmp_path / "x.rds"
    p.write_bytes(b"\x1f\x8b")
    monkeypatch.setattr(loaders.shutil, "which", lambda name: None)
    with pytest.raises(Blocker) as e:
        loaders.load([p], tmp_path / "o.h5ad")
    assert e.value.code == "r_unavailable" and e.value.exit_code == 4


def test_rds_missing_r_packages(tmp_path, monkeypatch):
    """With a stub Rscript that exits 3 the missing-packages blocker comes out."""
    stub = tmp_path / "Rscript"
    stub.write_text("#!/bin/sh\nprintf 'DR_INFO\\tmissing_packages\\tSeuratDisk\\n'\nexit 3\n")
    stub.chmod(0o755)
    monkeypatch.setattr(loaders.shutil, "which", lambda name: str(stub))
    p = tmp_path / "x.rds"
    p.write_bytes(b"x")
    with pytest.raises(Blocker) as e:
        loaders.load([p], tmp_path / "o.h5ad")
    assert e.value.code == "r_packages_missing" and e.value.extra["missing"] == ["SeuratDisk"]


def test_rds_stub_success_reports_class(tmp_path, monkeypatch, cnt):
    """A stub Rscript that writes an h5ad: the loader reads it and carries R's notes."""
    src = tmp_path / "made.h5ad"
    make_adata(sp.csr_matrix(cnt.astype(np.float32))).write_h5ad(src)
    stub = tmp_path / "Rscript"
    stub.write_text(
        "#!/bin/sh\n"
        f'cp {src} "$4"\n'
        "printf 'DR_INFO\\tclass\\tSeurat\\nDR_INFO\\tassays\\tRNA,Spatial\\n"
        "DR_INFO\\timages\\tslice1\\n'\n"
    )
    stub.chmod(0o755)
    monkeypatch.setattr(loaders.shutil, "which", lambda name: str(stub))
    p = tmp_path / "x.rds"
    p.write_bytes(b"x")
    res = loaders.load([p], tmp_path / "o.h5ad")
    assert res["format"] == "rds" and res["n_cells"] == len(cnt)
    assert any("Seurat" in n and "RNA,Spatial" in n for n in res["notes"])
    assert any("spatial" in n for n in res["notes"])


def test_mat_is_unsupported(tmp_path):
    p = tmp_path / "x.mat"
    p.write_bytes(b"MATLAB 5.0")
    with pytest.raises(Blocker) as e:
        loaders.load([p], tmp_path / "o.h5ad")
    assert e.value.code == "unsupported_format" and e.value.extra["detected"] == "mat"


def test_allen_style_hdf5_is_unsupported(tmp_path):
    import h5py

    p = tmp_path / "x.h5"
    with h5py.File(p, "w") as f:
        f.create_dataset("data", data=np.ones((3, 3)))
    with pytest.raises(Blocker) as e:
        loaders.load([p], tmp_path / "o.h5ad")
    assert e.value.code == "unsupported_format" and e.value.extra["detected"] == "hdf5"


def test_missing_input_blocks(tmp_path):
    with pytest.raises(Blocker) as e:
        loaders.load([tmp_path / "nope.csv"], tmp_path / "o.h5ad")
    assert e.value.code == "unreadable_input"


def test_dense_annotation_row_inside_matrix(tmp_path, cnt):
    """Like GSE124847: a CellType row sits among the gene rows."""
    p = write_dense(tmp_path / "t.tsv", cnt, True, sep="\t")
    lines = p.read_text().splitlines()
    lines.insert(1, "\t".join(["CellType", *["A", "B"] * (len(cnt) // 2)]))
    p.write_text("\n".join(lines) + "\n")
    res = loaders.load([p], tmp_path / "o.h5ad")
    a = _read(res["out"])
    assert a.n_vars == cnt.shape[1] and "CellType" in a.obs
    np.testing.assert_array_equal(_dense(a), cnt)
    assert any("non-numeric rows" in n for n in res["notes"])


def test_garbage_table_is_a_blocker_not_a_traceback(tmp_path):
    p = tmp_path / "bad.csv"
    p.write_text("a,b\nx,y\n")
    with pytest.raises(Blocker):
        loaders.load([p], tmp_path / "o.h5ad", genes_in="rows")
