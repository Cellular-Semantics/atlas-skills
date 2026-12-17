"""The declared output shapes, and what fails against them."""
import json

import h5py
import numpy as np
import pandas as pd
import pytest

from conftest import N_CELLS
from h5ad_obs import cli, profile_frame, read_obs
from h5ad_obs.reader import column_order, index_key
from h5ad_obs.schema import NAMES, check_output, schema, validate


def run(capsys, argv, code=0):
    assert cli.main(argv) == code
    return capsys.readouterr()


@pytest.mark.parametrize("name", NAMES)
def test_schema_flag_prints_each_schema(capsys, name):
    out = run(capsys, ["--schema", name])
    assert json.loads(out.out) == schema(name)


def test_target_is_still_required_without_schema(capsys):
    with pytest.raises(SystemExit) as e:
        cli.main([])
    assert e.value.code == 2
    assert "target" in capsys.readouterr().err


def test_every_cli_output_validates(capsys, served, tmp_path):
    url, _server = served
    summary = json.loads(run(capsys, [url, "--out", str(tmp_path / "o.parquet")]).out)
    assert validate(summary, "summary") == []
    assert summary["index"] == "cell_id"
    columns = json.loads(run(capsys, [url, "--list-columns"]).out)
    assert validate(columns, "columns") == []
    remote = json.loads(run(capsys, [url, "--profile"]).out)
    assert validate(remote, "profile") == []
    local = json.loads(run(capsys, [str(tmp_path / "o.parquet"), "--profile"]).out)
    assert validate(local, "profile") == []
    assert "range_requests" in remote and "range_requests" not in local


def test_a_profile_without_its_format_is_rejected():
    prof = profile_frame(pd.DataFrame({"a": [1, 2, 3]}))
    assert validate(prof, "profile") == []
    del prof["profile_format"]
    assert any("profile_format" in p for p in validate(prof, "profile"))


def test_a_profile_of_another_format_is_rejected():
    prof = profile_frame(pd.DataFrame({"a": [1, 2, 3]}))
    prof["profile_format"] = 2
    assert validate(prof, "profile")


def test_a_local_profile_with_byte_accounting_is_rejected():
    prof = profile_frame(pd.DataFrame({"a": [1, 2, 3]}))
    prof["range_requests"] = 4
    assert validate(prof, "profile")


def test_a_remote_profile_without_byte_accounting_is_rejected():
    prof = profile_frame(pd.DataFrame({"a": [1, 2, 3]}))
    prof["source_kind"] = "remote-h5ad"
    assert validate(prof, "profile")


def test_n_categories_must_match_the_kind():
    prof = profile_frame(pd.DataFrame({"a": pd.Categorical(["x", "y", "x"])}))
    assert validate(prof, "profile") == []
    prof["columns"][0]["n_categories"] = None
    assert validate(prof, "profile")


def test_an_unknown_field_is_rejected():
    prof = profile_frame(pd.DataFrame({"a": [1, 2, 3]}))
    prof["columns"][0]["note"] = "x"
    assert validate(prof, "profile")


def test_a_mismatch_prints_nothing_and_exits_3(capsys, served, monkeypatch, tmp_path):
    """A shape bug must not reach stdout, where an agent would read it as data."""
    url, _server = served
    import h5ad_obs.cli as c
    monkeypatch.setattr(c, "INDEX_NAME", "not-the-declared-name")
    real = c.read_obs

    def renamed(*a, **k):
        df, skipped, stats = real(*a, **k)
        df.index.name = "not-the-declared-name"
        return df, skipped, stats
    monkeypatch.setattr(c, "read_obs", renamed)
    out = run(capsys, [url, "--out", str(tmp_path / "o.parquet")], code=3)
    assert out.out == ""
    assert "does not match the summary schema" in out.err


def test_check_output_makes_numpy_json_safe():
    safe = check_output(profile_frame(pd.DataFrame({"a": np.arange(3)})), "profile")
    json.dumps(safe)


# ---- the obs index, wherever the file keeps it ----------------------------

def _write(path, *, index_attr=None, index_key_name="_index"):
    with h5py.File(path, "w") as f:
        obs = f.create_group("obs")
        if index_attr is not None:
            obs.attrs["_index"] = index_attr
        obs.attrs["column-order"] = np.array(["donor"], dtype=h5py.special_dtype(vlen=str))
        if index_key_name:
            obs.create_dataset(index_key_name, data=np.array([b"c1", b"c2", b"c3"]))
        obs.create_dataset("donor", data=np.array([b"d1", b"d1", b"d2"]))


def _read(path):
    return read_obs("file://x", opener=lambda _u, _b: open(path, "rb"))


def test_an_index_under_another_name_is_still_the_index(tmp_path):
    """AnnData names the index dataset in obs.attrs["_index"]. Assuming `_index`
    turned the cell ids into an ordinary column and dropped them as the index."""
    path = tmp_path / "barcodes.h5ad"
    _write(path, index_attr="barcodes", index_key_name="barcodes")
    df, _, _ = _read(path)
    assert list(df.columns) == ["donor"]
    assert df.index.name == "cell_id"
    assert list(df.index) == ["c1", "c2", "c3"]
    with h5py.File(path) as f:
        assert index_key(f["obs"]) == "barcodes"
        assert column_order(f["obs"]) == ["donor"]


def test_the_default_index_name_still_works_without_the_attribute(tmp_path):
    path = tmp_path / "plain.h5ad"
    _write(path)
    df, _, _ = _read(path)
    assert df.index.name == "cell_id" and list(df.index) == ["c1", "c2", "c3"]


def test_no_index_reports_none(tmp_path):
    path = tmp_path / "noindex.h5ad"
    _write(path, index_key_name=None)
    df, _, _ = _read(path)
    assert df.index.name is None
    assert len(df) == 3


def test_the_summary_counts_every_cell(capsys, served, tmp_path):
    url, _server = served
    summary = json.loads(run(capsys, [url, "--out", str(tmp_path / "o.csv"),
                                      "--format", "csv"]).out)
    assert summary["n_rows"] == N_CELLS
    assert (tmp_path / "o.csv").read_text().splitlines()[0].startswith("cell_id,")
