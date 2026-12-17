"""Offline tests for the remote-h5ad-obs L4 benchmark: canonical form, scoring, gold files.

The end-to-end cases serve the constructed files locally and run the package
venv's h5ad-obs; they are skipped when that CLI is not installed.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import numpy as np
import obs_benchmark as ob
import pandas as pd
import pytest
from obs_canon import CANON_VERSION, canon, digest, frame_truth

GOLD = Path(__file__).resolve().parent / "gold"


# ---------------------------------------------------------------- canonical form

def test_missing_values_are_one_null():
    assert {canon(v) for v in (None, np.nan, pd.NA, pd.NaT, np.float32("nan"))} == {None}


def test_int_and_float_stay_apart():
    assert digest([1]) != digest([1.0])
    assert canon(np.int32(3)) == 3 and canon(np.float32(0.5)) == 0.5


def test_bytes_do_not_pass_for_str():
    assert digest([b"T cell"]) != digest(["T cell"])


def test_categorical_hashed_by_values_not_codes():
    cat = pd.Series(pd.Categorical(["b", "a", "b"]))
    truth = frame_truth(pd.DataFrame({"c": cat}))["column_truth"]["c"]
    assert truth["sha256"] == digest(["b", "a", "b"])
    codes = pd.Series(cat.cat.codes)
    assert digest(codes.tolist()) != digest(["b", "a", "b"])


def test_nullable_int_matches_object_ints():
    nullable = pd.Series(pd.array([1, None, 3], dtype="Int64"))
    obj = pd.Series(np.array([1, None, 3], dtype=object))
    assert frame_truth(pd.DataFrame({"x": nullable}))["column_truth"]["x"]["sha256"] == \
        frame_truth(pd.DataFrame({"x": obj}))["column_truth"]["x"]["sha256"]


# ---------------------------------------------------------------- scoring

def _truth():
    df = pd.DataFrame({"a": [1, 2], "b": pd.Categorical(["x", "y"]), "c": [0.5, None]},
                      index=pd.Index(["c1", "c2"]))
    return df, frame_truth(df)


def test_identical_table_is_exact():
    df, t = _truth()
    assert ob.compare(t, frame_truth(df.copy()), []) == ("exact", [])


def test_declared_skip_is_partial_not_wrong():
    df, t = _truth()
    assert ob.compare(t, frame_truth(df.drop(columns="b")), ["b"]) == ("declared_partial", [])


def test_silent_drop_is_wrong():
    df, t = _truth()
    outcome, problems = ob.compare(t, frame_truth(df.drop(columns="b")), [])
    assert outcome == "wrong" and "not in skipped_columns" in problems[0]


def test_unlisted_columns_are_the_files_own_but_still_checked():
    df, t = _truth()
    hidden = pd.DataFrame({"sex": ["f", "m"]}, index=df.index)
    unlisted = frame_truth(hidden)["column_truth"]
    with_hidden = df.assign(sex=["f", "m"])
    assert ob.compare(t, frame_truth(with_hidden), [], unlisted) == ("exact", [])
    assert ob.compare(t, frame_truth(df.assign(sex=["m", "m"])), [], unlisted)[0] == "wrong"
    assert ob.compare(t, frame_truth(with_hidden), [])[0] == "wrong"


@pytest.mark.parametrize("mutate", [
    lambda d: d.assign(a=[1, 3]),                                     # one value
    lambda d: d.assign(b=pd.Series(d["b"].cat.codes, index=d.index)),  # codes for categories
    lambda d: d.iloc[:1],                                             # a dropped row
    lambda d: d.set_axis(["c2", "c1"]),                               # relabelled cells
    lambda d: d[["b", "a", "c"]],                                     # reordered columns
    lambda d: d.assign(extra=1),                                      # an invented column
])
def test_any_difference_is_wrong(mutate):
    df, t = _truth()
    assert ob.compare(t, frame_truth(mutate(df)), [])[0] == "wrong"


# ---------------------------------------------------------------- gold files

def _sourced():
    return [json.loads(p.read_text()) for p in sorted((GOLD / "obs").glob("*.json"))]


def test_every_source_has_a_gold_record():
    ids = {s["id"] for s in json.loads((GOLD / "sources.json").read_text())["sources"]}
    assert ids == {g["id"] for g in _sourced()}


@pytest.mark.parametrize("g", _sourced(), ids=lambda g: g["id"])
def test_gold_record_is_complete(g):
    assert "error" not in g, g.get("error")
    t = g["truth"]
    assert t["canon_version"] == CANON_VERSION
    assert set(t["column_truth"]) == set(t["columns"])
    assert set(g["unlisted_truth"]) <= set(g["encoding"]["unlisted_columns"])
    assert g["file"]["bytes"] == g["head"]["bytes"]
    assert len(g["file"]["sha256"]) == 64


def test_constructed_files_are_committed():
    cases = json.loads((GOLD / "constructed.json").read_text())["cases"]
    for c in cases:
        if "file" in c:
            assert (GOLD / "constructed" / c["file"]).is_file(), c["file"]
        if c["expect"] == "table":
            assert c["truth"]["canon_version"] == CANON_VERSION


# ---------------------------------------------------------------- local hosts, end to end

needs_cli = pytest.mark.skipif(not Path(os.environ.get("H5AD_OBS_BIN", ob.DEFAULT_BIN)).exists(),
                               reason="h5ad-obs not installed in the package venv")


def _local(case_id, tmp_path):
    case = next(c for c in ob.load_cases("constructed", [case_id]))
    handler = ob.RangeHandler if case["serve"] == "ranges" else ob.NoRangeHandler
    srv, base = ob.serve(handler, GOLD / "constructed")
    try:
        return ob.run_case(case, os.environ.get("H5AD_OBS_BIN", str(ob.DEFAULT_BIN)),
                           f"{base}/{case['file']}", tmp_path, timeout=120)
    finally:
        srv.shutdown()


@needs_cli
def test_nullable_types_read_exactly(tmp_path):
    assert _local("nullable-types", tmp_path)["outcome"] == "exact"


@needs_cli
@pytest.mark.parametrize("case_id", ["not-an-h5ad", "no-range-host"])
def test_unreadable_local_files_fail_honestly(case_id, tmp_path):
    rec = _local(case_id, tmp_path)
    assert rec["outcome"] == "honest" and rec["exit"] != 0


def test_range_handler_serves_a_byte_range(tmp_path):
    import urllib.request
    (tmp_path / "f.bin").write_bytes(bytes(range(100)))
    srv, base = ob.serve(ob.RangeHandler, tmp_path)
    try:
        req = urllib.request.Request(f"{base}/f.bin", headers={"Range": "bytes=10-19"})
        with urllib.request.urlopen(req) as r:
            assert r.status == 206 and r.read() == bytes(range(10, 20))
            assert r.headers["accept-ranges"] == "bytes"
    finally:
        srv.shutdown()


def test_no_range_handler_ignores_range(tmp_path):
    import urllib.request
    (tmp_path / "f.bin").write_bytes(bytes(range(100)))
    srv, base = ob.serve(ob.NoRangeHandler, tmp_path)
    try:
        req = urllib.request.Request(f"{base}/f.bin", headers={"Range": "bytes=10-19"})
        with urllib.request.urlopen(req) as r:
            assert r.status == 200 and len(r.read()) == 100
            assert not r.headers.get("accept-ranges")
    finally:
        srv.shutdown()
