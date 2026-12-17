"""The two pre-0.8 anndata obs layouts, and a file that is not HDF5 (#135).

- anndata 0.7: a categorical is a codes dataset whose ``categories`` attribute
  refers to ``obs/__categories/<name>``. Read as a plain array it gives codes.
- before 0.7: obs is one compound dataset; categories are in
  ``uns/<name>_categories``.

Both are read through the same localhost range server as the modern layout, so
the CLI path is tested too, not just the opener injection point.
"""
from __future__ import annotations

import http.server
import json
import threading

import h5py
import numpy as np
import pandas as pd
import pytest

from conftest import _RangeHandler
from h5ad_obs import cli, read_obs
from h5ad_obs.profile import profile_remote
from h5ad_obs.reader import ObsReadError, list_columns

N = 12
CELLS = [f"c{i:02d}" for i in range(N)]
TYPES = ["B cell", "T cell", "NK cell"]
CODES = np.array([i % 3 for i in range(N)], dtype="i1")
CODES[4] = -1  # a missing category
DONORS = [f"d{i % 2}" for i in range(N)]
COUNTS = np.arange(N, dtype="int32") * 10


def _s(values):
    return np.array([v.encode() for v in values], dtype="S")


def _expected_types():
    return [None if c < 0 else TYPES[c] for c in CODES]


@pytest.fixture(scope="module")
def legacy_path(tmp_path_factory):
    path = tmp_path_factory.mktemp("legacy") / "v07.h5ad"
    with h5py.File(path, "w") as f:
        f.create_dataset("X", data=np.zeros((N, 2)))
        obs = f.create_group("obs")
        obs.attrs["_index"] = "_index"
        obs.attrs["column-order"] = _s(["cell_type", "donor", "n_counts"])
        obs.create_dataset("_index", data=_s(CELLS))
        cats = obs.create_group("__categories")
        ref = cats.create_dataset("cell_type", data=_s(TYPES)).ref
        obs.create_dataset("cell_type", data=CODES).attrs["categories"] = ref
        obs.create_dataset("donor", data=_s(DONORS))
        obs.create_dataset("n_counts", data=COUNTS)
    return path


@pytest.fixture(scope="module")
def recarray_path(tmp_path_factory):
    path = tmp_path_factory.mktemp("recarray") / "v06.h5ad"
    rec = np.zeros(N, dtype=[("index", "S8"), ("cell_type", "i1"), ("donor", "S8"),
                             ("n_counts", "i4")])
    rec["index"], rec["cell_type"], rec["donor"], rec["n_counts"] = (
        _s(CELLS), CODES, _s(DONORS), COUNTS)
    with h5py.File(path, "w") as f:
        f.create_dataset("X", data=np.zeros((N, 2)))
        f.create_dataset("obs", data=rec)
        f.create_group("uns").create_dataset("cell_type_categories", data=_s(TYPES))
    return path


def _serve(path):
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _RangeHandler)
    server.payload = path.read_bytes()
    server.served_ranges = []
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_port}/{path.name}"


@pytest.fixture(params=["legacy_path", "recarray_path"])
def old_layout(request):
    server, url = _serve(request.getfixturevalue(request.param))
    yield url
    server.shutdown()


def test_categories_are_values_not_codes(old_layout):
    df, skipped, _ = read_obs(old_layout)
    assert isinstance(df["cell_type"].dtype, pd.CategoricalDtype)
    got = [None if pd.isna(v) else v for v in df["cell_type"]]
    assert got == _expected_types()
    assert list(df.columns) == ["cell_type", "donor", "n_counts"]
    assert skipped == []


def test_index_plain_columns_and_order_survive(old_layout):
    df, _, _ = read_obs(old_layout)
    assert df.index.name == "cell_id" and list(df.index) == CELLS
    assert list(df["donor"]) == DONORS and list(df["n_counts"]) == list(COUNTS)


def test_a_column_subset(old_layout):
    df, _, _ = read_obs(old_layout, columns=["donor"])
    assert list(df.columns) == ["donor"] and list(df.index) == CELLS


def test_an_unknown_column_is_refused(old_layout):
    with pytest.raises(ObsReadError, match="Unknown obs column"):
        read_obs(old_layout, columns=["nope"])


def test_list_columns_names_categoricals_and_hides_the_store(old_layout):
    cols, _ = list_columns(old_layout)
    assert [c["name"] for c in cols] == ["cell_type", "donor", "n_counts"]
    assert cols[0]["kind"] == "categorical"


def test_profile_sees_the_categories(old_layout):
    prof, _ = profile_remote(old_layout)
    assert prof["n_rows"] == N and prof["source_kind"] == "remote-h5ad"
    col = {c["name"]: c for c in prof["columns"]}["cell_type"]
    assert col["kind"] == "categorical" and col["n_unique"] == len(TYPES)
    assert col["sample"] and set(col["sample"]) <= set(TYPES)


def test_cli_writes_the_values(old_layout, tmp_path, capsys):
    out = tmp_path / "obs.parquet"
    assert cli.main([old_layout, "--out", str(out)]) == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["skipped_columns"] == [] and "__categories" not in summary["columns"]
    df = pd.read_parquet(out)
    assert [None if pd.isna(v) else v for v in df["cell_type"]] == _expected_types()


def test_not_hdf5_is_a_clear_error(tmp_path, capsys):
    page = tmp_path / "moved.h5ad"
    page.write_text("<!doctype html><title>Moved</title>\n")
    server, url = _serve(page)
    try:
        assert cli.main([url, "--out", str(tmp_path / "obs.parquet")]) == 1
    finally:
        server.shutdown()
    err = capsys.readouterr().err
    assert err.startswith("error: Could not open the file as HDF5")
    assert "Traceback" not in err
    assert not (tmp_path / "obs.parquet").exists()
