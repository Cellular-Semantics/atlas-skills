"""`h5ad-obs --check`: what it flags, by code, and what it leaves alone."""
import copy
import json

import pandas as pd
import pytest

from h5ad_obs import cli, profile_frame
from h5ad_obs.check import check_file, check_profile_obj
from h5ad_obs.schema import validate


def codes(verdict):
    return [p["code"] for p in verdict["problems"]]


def frame(n=6):
    return pd.DataFrame(
        {"cell_type": pd.Categorical(["T", "B"] * (n // 2)), "donor": [f"d{i % 2}" for i in range(n)]},
        index=pd.Index([f"c{i}" for i in range(n)], name="cell_id"))


# --- obs tables: what the CLI writes passes --------------------------------------

def test_every_table_the_cli_writes_passes(capsys, served, tmp_path):
    url, _server = served
    for fmt in ("parquet", "csv", "tsv"):
        out = tmp_path / f"obs.{fmt}"
        assert cli.main([url, "--format", fmt, "--out", str(out)]) == 0
        capsys.readouterr()
        verdict = check_file(out)
        assert verdict["ok"], (fmt, verdict)
        assert validate(verdict, "check") == []


@pytest.mark.parametrize("fmt", ["parquet", "csv", "tsv"])
def test_a_derived_table_that_keeps_the_index_passes(tmp_path, fmt):
    """Subsetting, reordering, adding a column: all fine, as long as the ids stay."""
    df = frame()
    df = df[df["cell_type"] == "T"][["donor", "cell_type"]].assign(note="x")
    path = tmp_path / f"subset_obs.{fmt}"
    if fmt == "parquet":
        df.to_parquet(path)
    else:
        df.to_csv(path, sep="\t" if fmt == "tsv" else ",")
    assert check_file(path)["ok"]


def test_cell_id_as_a_plain_column_passes(tmp_path):
    path = tmp_path / "obs.parquet"
    frame().reset_index().to_parquet(path)
    assert check_file(path)["ok"]


# --- obs tables: what fails ------------------------------------------------------

@pytest.mark.parametrize("fmt", ["parquet", "csv", "tsv"])
def test_a_table_written_without_its_index_loses_the_cell_ids(tmp_path, fmt):
    path = tmp_path / f"obs.{fmt}"
    if fmt == "parquet":
        frame().reset_index(drop=True).to_parquet(path)
    else:
        frame().to_csv(path, sep="\t" if fmt == "tsv" else ",", index=False)
    v = check_file(path)
    assert codes(v) == ["missing_cell_id"]
    assert "index=True" in v["problems"][0]["message"]


def test_a_renamed_index_is_named_in_the_hint(tmp_path):
    path = tmp_path / "obs.csv"
    df = frame()
    df.index.name = None
    df.reset_index().to_csv(path, index=False)          # the ids land in `index`
    v = check_file(path)
    assert codes(v) == ["missing_cell_id"]
    assert "`index`" in v["problems"][0]["message"]


def test_repeated_cell_ids_are_flagged(tmp_path):
    path = tmp_path / "obs.parquet"
    pd.concat([frame(), frame()]).to_parquet(path)
    v = check_file(path)
    assert codes(v) == ["duplicate_cell_id"]
    assert "6 `cell_id`" in v["problems"][0]["message"]


def test_missing_cell_ids_are_flagged(tmp_path):
    path = tmp_path / "obs.tsv"
    path.write_text("cell_id\tcell_type\nc1\tT\n\tB\n")
    assert codes(check_file(path)) == ["null_cell_id"]


def test_an_empty_table_is_flagged(tmp_path):
    path = tmp_path / "obs.tsv"
    path.write_text("cell_id\tcell_type\n")
    assert codes(check_file(path)) == ["empty_table"]
    path.write_text("")
    assert codes(check_file(path)) == ["empty_table"]


def test_the_wrong_separator_is_flagged(tmp_path):
    tsv = tmp_path / "obs.tsv"
    frame().to_csv(tsv)                                   # commas, under a .tsv name
    assert codes(check_file(tsv)) == ["wrong_separator"]
    csv = tmp_path / "obs.csv"
    frame().to_csv(csv, sep="\t")
    assert codes(check_file(csv)) == ["wrong_separator"]


def test_a_corrupt_parquet_is_unreadable(tmp_path):
    path = tmp_path / "obs.parquet"
    path.write_bytes(b"not parquet")
    assert codes(check_file(path)) == ["unreadable"]


def test_unknown_and_missing_files(tmp_path):
    assert codes(check_file(tmp_path / "obs.xlsx")) == ["unknown_kind"]
    assert codes(check_file(tmp_path / "nope.parquet")) == ["missing_file"]


# --- profiles --------------------------------------------------------------------

def profile(n=3000):
    df = pd.DataFrame({
        "cell_type": pd.Categorical(["T", "B", "NK"] * (n // 3)),
        "lab": ["V1"] * n,
        "score": [i / n for i in range(n)],
        "age": [str(6 + i % 30) for i in range(n)],
    })
    return profile_frame(df, source="x")


def test_a_real_profile_passes(capsys, served):
    url, _server = served
    assert cli.main([url, "--profile"]) == 0
    remote = json.loads(capsys.readouterr().out)
    assert check_profile_obj(remote) == []
    assert check_profile_obj(profile()) == []
    assert check_profile_obj(profile(30)) == []          # every row scanned


def _broken(change):
    p = copy.deepcopy(profile())
    change(p)
    return [c["code"] for c in check_profile_obj(p)]


def _col(p, name):
    return next(c for c in p["columns"] if c["name"] == name)


@pytest.mark.parametrize(("change", "code"), [
    (lambda p: p.pop("profile_format"), "schema"),
    (lambda p: p.update(n_columns=5), "n_columns_mismatch"),
    (lambda p: p["columns"].append(copy.deepcopy(p["columns"][0])), "duplicate_column"),
    (lambda p: p.update(n_scanned=4000), "scanned_exceeds_rows"),
    (lambda p: _col(p, "cell_type").update(n_unique=7), "unique_count_mismatch"),
    (lambda p: _col(p, "score").update(n_unique=2500), "unique_exceeds_scan"),
    (lambda p: _col(p, "score").update(n_unique_estimated=False), "estimate_flag_wrong"),
    (lambda p: _col(p, "age").update(constant=True), "constant_contradiction"),
    (lambda p: _col(p, "score")["numeric"].update(min=2.0), "numeric_range_disordered"),
])
def test_a_profile_that_does_not_add_up_is_flagged(change, code):
    assert code in _broken(change)


def test_an_exact_count_above_the_rows_is_flagged():
    p = profile(30)
    _col(p, "score").update(n_unique=31)
    assert "unique_exceeds_rows" in [c["code"] for c in check_profile_obj(p)]


def test_a_profile_file_that_is_not_json_is_flagged(tmp_path):
    path = tmp_path / "profile.json"
    path.write_text('{"profile_format": 1, ')
    assert codes(check_file(path)) == ["not_json"]
    path.write_text("[]")
    assert codes(check_file(path)) == ["not_a_profile"]


# --- the CLI -----------------------------------------------------------------------

def test_cli_check_passes_quietly(capsys, tmp_path):
    path = tmp_path / "obs.parquet"
    frame().to_parquet(path)
    assert cli.main([str(path), "--check"]) == 0
    out = capsys.readouterr()
    verdict = json.loads(out.out)
    assert verdict == {"path": str(path), "kind": "obs-table", "ok": True, "problems": []}
    assert out.err == ""


def test_cli_check_fails_with_a_verdict_and_a_message(capsys, tmp_path):
    path = tmp_path / "obs.csv"
    frame().to_csv(path, index=False)
    assert cli.main([str(path), "--check"]) == 1
    out = capsys.readouterr()
    assert json.loads(out.out)["problems"][0]["code"] == "missing_cell_id"
    assert "missing_cell_id" in out.err


def test_cli_check_reads_a_profile(capsys, tmp_path):
    path = tmp_path / "p.json"
    path.write_text(json.dumps(profile()))
    assert cli.main([str(path), "--check"]) == 0
    assert json.loads(capsys.readouterr().out)["kind"] == "profile"
