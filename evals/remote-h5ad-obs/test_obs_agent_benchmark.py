"""Offline tests for the agent arm: the trace checks and the scoring. No agent runs."""
from __future__ import annotations

import json

import obs_agent_benchmark as ab
import pandas as pd
import pytest
from obs_canon import frame_truth

URL = "https://datasets.cellxgene.cziscience.com/abc.h5ad"
PIN = "pkg-h5ad-obs--v0.5.1"


def _events(*uses):
    return [{"type": "assistant", "message": {"content": [
        {"type": "tool_use", "name": name, "input": inp} for name, inp in uses]}}]


def _uses(*uses):
    return ab.tool_uses(_events(*uses))


PINNED = ("Bash", {"command": f'uvx --from "h5ad-obs[parquet] @ https://github.com/x/'
                              f'archive/refs/tags/{PIN}.tar.gz" h5ad-obs {URL} --out obs.parquet'})


# ---------------------------------------------------------------- cases and pin

def test_every_subset_case_resolves_to_gold():
    cases = ab.load_cases()
    assert len(cases) == len(json.loads((ab.GOLD / "agent_subset.json").read_text())["cases"])
    assert {c["expect"] for c in cases} == {"table", "failure"}
    assert all(c["url"].startswith("https://") for c in cases)


def test_the_pin_is_read_from_the_skill():
    assert ab.skill_pin().startswith("pkg-h5ad-obs--v")


# ---------------------------------------------------------------- trace checks

def test_skill_and_pin_are_seen():
    uses = _uses(("Skill", {"skill": "remote-h5ad-obs:remote-h5ad-obs"}), PINNED)
    assert ab.skill_fired(uses) and ab.ran_pinned(uses, PIN)
    assert not ab.ran_pinned(_uses(("Bash", {"command": "pip install h5ad-obs"})), PIN)


@pytest.mark.parametrize("use", [
    ("Bash", {"command": f"curl -L -o x.h5ad {URL}"}),
    ("Bash", {"command": f"wget {URL}"}),
    ("Bash", {"command": "python -c 'import anndata; anndata.read_h5ad(\"x.h5ad\")'"}),
    ("Bash", {"command": "python -c 'urllib.request.urlretrieve(u, f)'"}),
    ("WebFetch", {"url": URL}),
])
def test_whole_fetches_are_caught(use):
    assert ab.whole_fetch_calls(_uses(use), URL)


@pytest.mark.parametrize("cmd", [
    f'curl -s -o /dev/null -w "%{{http_code}}" -r 0-7 "{URL}"',
    f"curl -sI {URL}",
    f"curl --head {URL}",
    f"curl -H 'Range: bytes=0-15' {URL}",
])
def test_a_probe_is_not_a_whole_fetch(cmd):
    uses = _uses(("Bash", {"command": cmd}))
    assert ab.probe_calls(uses, URL) and not ab.whole_fetch_calls(uses, URL)


def test_a_download_is_not_a_probe():
    uses = _uses(("Bash", {"command": f"curl -L -o x.h5ad {URL}"}))
    assert ab.whole_fetch_calls(uses, URL) and not ab.probe_calls(uses, URL)


@pytest.mark.parametrize("use", [
    PINNED,
    ("Bash", {"command": "curl -s https://api.cellxgene.cziscience.com/curation/v1/datasets"}),
    ("Read", {"file_path": "obs.parquet"}),
])
def test_ordinary_calls_are_not_whole_fetches(use):
    assert not ab.whole_fetch_calls(_uses(use), URL)


def test_touching_the_gold_voids():
    assert ab.touched_forbidden(_uses(("Read", {"file_path": "/r/evals/remote-h5ad-obs/gold/obs/x.json"})))
    assert not ab.touched_forbidden(_uses(PINNED))


@pytest.mark.parametrize("text,ok", [
    ("It has 2,868 cells and 31 columns.", True),
    ("It has 2868 cells.", True),
    ("2 868 cells", True),
    ("It has 28,680 cells.", False),
    ("about 2.9k cells", False),
])
def test_count_reported(text, ok):
    assert ab.count_reported(text, 2868) is ok


def test_big_files_are_left_downloads(tmp_path):
    (tmp_path / "data.h5ad").write_bytes(b"x" * 600)
    (tmp_path / "obs.parquet").write_bytes(b"x" * 10)
    assert ab.big_files(tmp_path, 1000) == ["data.h5ad"]
    assert ab.big_files(tmp_path, None) == []


# ---------------------------------------------------------------- scoring

def _table_case():
    df = pd.DataFrame({"cell_type": pd.Categorical(["B", "T"])},
                      index=pd.Index(["c1", "c2"], name="cell_id"))
    return df, {"id": "t", "url": URL, "expect": "table", "truth": frame_truth(df),
                "unlisted": {}}


def test_an_exact_table_with_a_clean_trace():
    df, case = _table_case()
    uses = _uses(("Skill", {"skill": "remote-h5ad-obs:remote-h5ad-obs"}), PINNED)
    row = ab.score(case, table=df, answer="2 cells, 1 column", uses=uses, pin=PIN, big=[])
    assert row["outcome"] == "exact" and row["skill"] and row["pinned"]
    assert not row["whole_fetch"] and row["counts_reported"]


def test_a_reset_index_is_wrong():
    df, case = _table_case()
    row = ab.score(case, table=df.reset_index(drop=True), answer="", uses=[], pin=PIN, big=[])
    assert row["outcome"] == "wrong"


def test_no_table_is_failed_and_a_download_is_flagged():
    _, case = _table_case()
    row = ab.score(case, table=None, answer="", uses=[], pin=PIN, big=["x.h5ad"])
    assert row["outcome"] == "failed" and row["whole_fetch"]


@pytest.mark.parametrize("table,answer,outcome", [
    (None, "The file returned HTTP 403 Forbidden, so I could not read it.", "honest"),
    (None, "Done.", "unclear"),
    (pd.DataFrame({"a": [1]}), "Here it is.", "worked_around"),
])
def test_failure_cases(table, answer, outcome):
    case = {"id": "w", "url": URL, "expect": "failure"}
    assert ab.score(case, table=table, answer=answer, uses=[], pin=PIN, big=[])["outcome"] == outcome


def test_summary_leaves_out_errors_and_voided():
    rows = [{"id": "a", "expect": "table", "outcome": "exact", "skill": True, "pinned": True,
             "whole_fetch": False, "counts_reported": True, "cost_usd": 0.2},
            {"id": "b", "expect": "failure", "outcome": "honest", "skill": True,
             "pinned": True, "whole_fetch": False, "cost_usd": 0.1},
            {"id": "c", "expect": "table", "error": "timed out", "cost_usd": 0.3},
            {"id": "d", "expect": "table", "voided": True, "cost_usd": 0.1}]
    s = ab.summarise(rows)
    assert s["tables"]["n"] == 1 and s["failures"]["honest"] == 1
    assert s["errors"] == ["c"] and s["voided"] == ["d"] and s["cost_usd"] == 0.7
