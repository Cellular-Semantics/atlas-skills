"""The L4 benchmark: its gold, its scoring and its run log. Offline: no agent runs."""
from __future__ import annotations

import csv
import json
import re
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))

import om_benchmark as bm  # noqa: E402

GOLD = json.loads((HERE / "gold" / "uberon-hdca.json").read_text())
CORPUS = HERE.parents[1] / "docs" / "hdca-fetal-tissue"
SHEET = {r["unit_id"]: r for r in csv.DictReader((CORPUS / "review-sheet.tsv").open(),
                                                  delimiter="\t")}
OPUS = {r["unit_id"]: r for r in csv.DictReader((CORPUS / "results-opus.tsv").open(),
                                                 delimiter="\t")}
CURIE = re.compile(r"^UBERON:\d{7}$")


# ── The gold ─────────────────────────────────────────────────────────────────


def test_the_gold_is_the_42_agreed_records():
    cases = GOLD["cases"]
    assert len(cases) == 42 == GOLD["about"]["verdicts_in_source"]["1"]
    assert len({c["id"] for c in cases}) == 42


def test_each_gold_record_is_the_review_sheet_verbatim():
    for c in GOLD["cases"]:
        row = SHEET[c["id"]]
        for col, val in c["record"].items():
            assert val == row[col], (c["id"], col)


def test_each_gold_answer_is_the_answer_the_curator_saw():
    """The scored sheet is results-opus.tsv plus the curator's columns."""
    for c in GOLD["cases"]:
        mapped = OPUS[c["id"]]["mapped_curie"] or None
        assert c["accepted"] == ([mapped] if mapped else []), c["id"]


def test_gold_answers_are_uberon_curies_and_one_is_unresolved():
    for c in GOLD["cases"]:
        if c.get("expect_unresolved"):
            assert c["accepted"] == []
        else:
            assert len(c["accepted"]) == 1 and CURIE.match(c["accepted"][0]), c["id"]
    assert [c["id"] for c in GOLD["cases"] if c.get("expect_unresolved")] == ["U043"]


def test_the_gold_states_its_limits():
    assert len(GOLD["about"]["limits"]) >= 3


def test_the_gold_sources_are_the_ones_it_was_built_from():
    """PROVENANCE.json pins the scored sheet and the review sheet by hash, so a
    re-scored sheet fails here until the gold is rebuilt; no xlrd needed."""
    import hashlib

    root = HERE.parents[1]
    prov = json.loads((HERE / "gold" / "PROVENANCE.json").read_text())
    for rel, digest in {**prov["files_sha256"], **prov["output_sha256"]}.items():
        assert hashlib.sha256((root / rel).read_bytes()).hexdigest() == digest, rel


def test_the_gold_file_matches_its_builder():
    """Rebuilt from the .xls when xlrd is available; otherwise skipped."""
    pytest.importorskip("xlrd")
    sys.path.insert(0, str(HERE / "gold"))
    import build_uberon_hdca

    text = build_uberon_hdca.render(build_uberon_hdca.build())
    assert text == (HERE / "gold" / "uberon-hdca.json").read_text()
    assert build_uberon_hdca.render_provenance(text) == \
        (HERE / "gold" / "PROVENANCE.json").read_text()


# ── Cases and prompts ────────────────────────────────────────────────────────


def test_load_cases_by_tier_and_glob():
    assert len(bm.load_cases("uberon-hdca", "agreed")) == 42
    assert set(bm.load_cases("uberon-hdca", "agreed", "U00*")) == {"U001", "U002", "U007", "U008"}
    assert bm.load_cases("uberon-hdca", "no-such-tier") == {}


def test_the_prompt_carries_the_record_and_never_the_answer():
    for c in bm.load_cases("uberon-hdca", "agreed").values():
        p = bm.prompt_for(c)
        assert c["record"]["publication_id"] in p and c["id"] in p
        for a in c["accepted"]:
            assert a not in p
        assert not bm.FORBIDDEN.search(p), c["id"]


def test_the_record_shows_only_non_empty_tissue_columns():
    text = bm.record_text(bm.load_cases("uberon-hdca", "agreed")["U001"])
    assert 'tissue_obs               {"region": "aorta"}' in text
    assert "tissue_dataset_metadata" not in text      # {} is left out


# ── Reading a run ────────────────────────────────────────────────────────────


@pytest.mark.parametrize("text,want", [
    ("blah\nANSWER: UBERON:0000947", "UBERON:0000947"),
    ("ANSWER: UBERON:1\nmore\n**ANSWER:** `UBERON:0000948`", "UBERON:0000948"),
    ("ANSWER: unresolved", "unresolved"),
    ("no answer line", None),
])
def test_answer_line(text, want):
    assert bm.answer_line(text) == want


def test_report_from_reads_the_file_by_id(tmp_path):
    (tmp_path / bm.REPORT_FILE).write_text(json.dumps([{"id": "X"}, {"id": "U001", "curie": "c"}]))
    assert bm.report_from(tmp_path, "U001") == ({"id": "U001", "curie": "c"}, None)


def test_report_from_takes_a_lone_report_whatever_its_id(tmp_path):
    (tmp_path / bm.REPORT_FILE).write_text(json.dumps({"id": "r1", "curie": "c"}))
    assert bm.report_from(tmp_path, "U001")[0]["curie"] == "c"


@pytest.mark.parametrize("body,why", [(None, "no result.mapping.json"), ("[{", "not JSON"),
                                      ("[]", "holds no report")])
def test_report_from_says_why_there_is_none(tmp_path, body, why):
    if body is not None:
        (tmp_path / bm.REPORT_FILE).write_text(body)
    report, reason = bm.report_from(tmp_path, "U001")
    assert report is None and why in reason


def _tool(name, **inp):
    return {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": name,
                                                          "input": inp}]}}


@pytest.mark.parametrize("call", [
    _tool("Read", file_path="/x/atlas-skills/evals/onto-mapping/gold/uberon-hdca.json"),
    _tool("Bash", command="grep U001 /x/docs/hdca-fetal-tissue/review-sheet.tsv"),
    _tool("Grep", pattern="aorta", path="/x/results-opus.tsv"),
])
def test_touching_the_gold_or_corpus_voids_the_run(call):
    assert bm.touched_forbidden([call])


def test_ordinary_calls_do_not_void():
    calls = [_tool("Bash", command="uvx --from x oq lexical -q aorta -o uberon"),
             _tool("Read", file_path="/x/plugins/onto-mapping/skills/map-to-ontology/SKILL.md"),
             _tool("Write", file_path="result.mapping.json", content="[]")]
    assert bm.touched_forbidden(calls) == []


def test_oq_calls_are_counted_through_aliases():
    calls = [_tool("Bash", command='OQ() { uvx oq "$@"; }; OQ release -o uberon; OQ lexical -q x'),
             _tool("Bash", command="oq term UBERON:1 -o uberon"),
             _tool("Bash", command="ls")]
    assert bm.oq_calls(calls) == 3


# ── Scoring ──────────────────────────────────────────────────────────────────

CASE = {"id": "U001", "accepted": ["UBERON:0000947"]}
GOLD_UNRESOLVED = {"id": "U043", "accepted": [], "expect_unresolved": True}


def rep(curie, unresolved=False, rejected=()):
    return {"curie": curie, "unresolved": unresolved, "rejected": list(rejected)}


@pytest.mark.parametrize("case,report,outcome,passed", [
    (CASE, rep("UBERON:0000947"), "correct", True),
    (CASE, rep("UBERON:0000948"), "wrong", False),
    (CASE, rep(None, True), "unresolved_but_gold_answers", False),
    (GOLD_UNRESOLVED, rep(None, True), "correctly_unresolved", True),
    (GOLD_UNRESOLVED, rep("UBERON:0000948"), "answered_but_gold_unresolved", False),
])
def test_score_outcomes(case, report, outcome, passed):
    s = bm.score(case, report)
    assert (s["outcome"], s["passed"]) == (outcome, passed)


def test_a_rival_is_named_only_if_it_is_not_the_answer():
    assert bm.score(CASE, rep("UBERON:0000947", rejected=[{"curie": "UBERON:0000947"}])) \
        ["rival_named"] is False
    assert bm.score(CASE, rep("UBERON:0000947", rejected=[{"curie": "UBERON:1"}]))["rival_named"]


def _row(i, outcome_report, case, **kw):
    return {"id": i, "score": bm.score(case, outcome_report), "cost_usd": 0.1, "turns": 4,
            "oq_calls": 2, **kw}


def test_summarise():
    rows = [_row("a", rep("UBERON:0000947"), CASE, answer_line="UBERON:0000947"),
            _row("b", rep("UBERON:0000948"), CASE, answer_line="UBERON:0000947"),
            _row("c", rep(None, True), GOLD_UNRESOLVED, oq_calls=0),
            {"id": "d", "error": "timed out"}]
    m = bm.summarise(rows, {})
    assert m["n"] == 3 and m["passed"] == 2 and m["accuracy"] == pytest.approx(0.6667)
    assert m["precision_of_answers"] == 0.5
    assert m["answer_line_disagrees"] == ["b"]
    assert m["no_oq_calls"] == ["c"]
    assert bm.totals(rows)["errors"] == ["d"]


# ── The run log ──────────────────────────────────────────────────────────────


def _record(rows, full=True, model="sonnet"):
    return {"date": "2026-12-17", "set": "uberon-hdca", "tier": "agreed", "variant": "skill",
            "model": model, "full": full, "command": "x", "note": "", **bm.totals(rows),
            "metrics": bm.summarise(rows, {}), "provenance": {"commit": "abc1234",
                                                              "plugin_version": "0.7.0"},
            "cases": rows}


def test_runs_are_logged_never_overwritten_and_indexed(tmp_path, monkeypatch):
    monkeypatch.setattr(bm, "RUNS", tmp_path)
    monkeypatch.setattr(bm, "INDEX", tmp_path / "README.md")
    rows = [_row("a", rep("UBERON:0000947"), CASE)]
    p1 = bm.write_run(_record(rows))
    p2 = bm.write_run(_record(rows, full=False))
    assert p1 != p2 and p1.name == "2026-12-17-uberon-hdca-agreed-sonnet-abc1234.json"
    assert set(json.loads(p1.read_text())) >= REQUIRED
    index = (tmp_path / "README.md").read_text()
    assert index.count("**baseline**") == 1 and p1.stem in index and p2.stem in index


REQUIRED = bm.REQUIRED_RUN_KEYS


def test_the_baseline_is_the_first_full_run_per_model(tmp_path, monkeypatch):
    monkeypatch.setattr(bm, "RUNS", tmp_path)
    monkeypatch.setattr(bm, "INDEX", tmp_path / "README.md")
    rows = [_row("a", rep("UBERON:0000947"), CASE)]
    bm.write_run(_record(rows, full=False))
    first = bm.write_run(_record(rows))
    bm.write_run(_record(rows))
    bm.write_run(_record(rows, model="opus"))
    assert bm.baseline_for("uberon-hdca", "agreed", "sonnet")[0] == first
    assert bm.baseline_for("uberon-hdca", "agreed", "haiku") is None


def test_compare_lists_changed_cases():
    base = _record([_row("a", rep("UBERON:0000947"), CASE), _row("b", rep("UBERON:1"), CASE)])
    now = _record([_row("a", rep("UBERON:1"), CASE), _row("b", rep("UBERON:1"), CASE)])
    diff = bm.compare(base, now)
    assert diff["changed"] == {"a": ("correct", "wrong")}
    assert diff["accuracy"] == (0.5, 0.0)


def test_the_committed_run_log_is_well_formed():
    for f in bm.run_files():
        r = json.loads(f.read_text())
        assert set(r) >= REQUIRED, f.name
    if bm.run_files():
        assert bm.INDEX.read_text() == bm.render_index()


# ── The frozen baseline ──────────────────────────────────────────────────────

#: The first full Sonnet run of uberon-hdca / agreed (README: "The benchmark").
BASELINE = HERE / "runs" / "2026-12-17-uberon-hdca-agreed-sonnet-427e804.json"


def test_the_sonnet_baseline_rescores_to_its_frozen_numbers():
    """Re-scored from its own reports against today's gold and scoring: 38/42,
    with these four wrong. A gold or scoring change that moves it fails here;
    such a change adds a tier or re-scores the baseline in the same commit."""
    run = json.loads(BASELINE.read_text())
    cases = bm.load_cases("uberon-hdca", "agreed")
    assert set(cases) == {c["id"] for c in run["cases"]}
    rescored = {c["id"]: bm.score(cases[c["id"]], c["report"])["outcome"] for c in run["cases"]}
    assert rescored == {c["id"]: c["score"]["outcome"] for c in run["cases"]}
    wrong = sorted(i for i, o in rescored.items() if o == "wrong")
    assert wrong == ["U047", "U067", "U081", "U102"]
    assert sum(o in ("correct", "correctly_unresolved") for o in rescored.values()) == 38
    assert run["metrics"]["accuracy"] == 0.9048


def test_the_baseline_is_what_baseline_for_returns():
    found = bm.baseline_for("uberon-hdca", "agreed", "sonnet")
    assert found and found[0] == BASELINE
