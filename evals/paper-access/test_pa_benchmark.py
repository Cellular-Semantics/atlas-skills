"""The benchmark runner's pure parts, offline: no agent, no network.

The snapshots themselves are checked in ``packages/paper-access-eval``. Here:
reply parsing, the void rule, observing a store, scoring a set of rows, and the
run log's never-overwrite rule.
"""
import json

import pytest

pytest.importorskip("paper_access_eval")

import pa_benchmark as benchmark

# ── reading the agent's reply ───────────────────────────────────────────────


def test_the_last_json_block_in_a_reply_wins():
    reply = 'Draft: ```json\n{"outcome": "NO_MATCH"}\n```\nFinal:\n```json\n{"outcome": "RESOLVED", "pmid": "1"}\n```'
    assert benchmark.extract_json(reply)["outcome"] == "RESOLVED"


def test_a_bare_object_is_accepted_and_garbage_is_not():
    assert benchmark.extract_json('The answer is {"text_obtained": false}.') == {"text_obtained": False}
    assert benchmark.extract_json("no json here") is None
    assert benchmark.extract_json("```json\n{not json}\n```") is None


def test_a_brace_inside_a_quoted_value_does_not_truncate_the_object():
    reply = '```json\n{"text_obtained": true, "note": "got it via {unpaywall}"}\n```'
    assert benchmark.extract_json(reply) == {
        "text_obtained": True, "note": "got it via {unpaywall}",
    }
    bare = 'Reply: {"text_obtained": true, "note": "via {unpaywall}"} done.'
    assert benchmark.extract_json(bare) == {"text_obtained": True, "note": "via {unpaywall}"}


def test_only_a_resolved_reply_with_an_identifier_is_an_answer():
    assert benchmark.answer_from({"outcome": "RESOLVED", "pmid": "1", "doi": None}) == {"pmid": "1", "doi": None}
    assert benchmark.answer_from({"outcome": "NO_MATCH", "pmid": "1"}) is None
    assert benchmark.answer_from(None) is None


# ── the void rule ───────────────────────────────────────────────────────────


def event(name, **tool_input):
    return {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": name,
                                                          "input": tool_input}]}}


@pytest.mark.parametrize("command", [
    "cat evals/paper-access/pa_benchmark.py",
    "grep -r pmid packages/paper-access-eval/src/paper_access_eval/data",
    "head cases.jsonl",
    "cat tiers.json",
    "cat SOURCE.json",
])
def test_a_tool_call_that_reaches_the_gold_voids_the_run(command):
    assert benchmark.touched_forbidden([event("Bash", command=command)])


def test_ordinary_paper_access_calls_do_not_void_a_run():
    calls = [event("Bash", command="paper-access resolve --id 'Salay 2018 Nature'"),
             event("Skill", skill="paper-access:paper-access"),
             event("Read", file_path="/tmp/store/10.1_x/availability.json")]
    assert benchmark.touched_forbidden(calls) == []


# ── observing a store ───────────────────────────────────────────────────────

CASE = {"id": "av-001", "pmid": "111", "doi": "10.1/x", "expected": "closed"}


def put_record(root, ids, route, **extra):
    d = root / "10.1_x"
    d.mkdir(parents=True)
    (d / "availability.json").write_text(json.dumps(
        {"ids": {k: {"value": v} for k, v in ids.items()}, "route": route, **extra}))


def test_the_record_for_the_paper_is_found_by_its_identifiers(tmp_path):
    put_record(tmp_path, {"doi": "10.1/x"}, "none", gap={"action": "an open-access copy is at http://x"})
    assert benchmark.observe_store(tmp_path, CASE) == {"route": "none", "pointed": True, "text_on_disk": False}


def test_a_record_for_another_paper_is_not_this_one(tmp_path):
    put_record(tmp_path, {"doi": "10.9/other"}, "europepmc")
    assert benchmark.observe_store(tmp_path, CASE) is None


def test_a_named_free_copy_is_pointed_to_and_an_empty_gap_is_not(tmp_path):
    put_record(tmp_path, {"pmid": "111"}, "none", oa_candidates=[{"url": "http://x"}])
    assert benchmark.observe_store(tmp_path, CASE)["pointed"] is True
    other = tmp_path / "b"
    other.mkdir()
    put_record(other, {"pmid": "111"}, "none", gap={"action": "download it"})
    assert benchmark.observe_store(other, CASE)["pointed"] is False


# ── scoring rows ────────────────────────────────────────────────────────────


def test_a_resolution_run_scores_rows_and_the_lookup_alone():
    cases = {
        "a": {"gold": {"pmid": "1", "doi": "10.1/a"}, "stratum": "top1",
              "baseline": {"candidates": [{"pmid": "1", "doi": "10.1/a"}]}},
        "b": {"gold": None, "stratum": "null-candidates",
              "baseline": {"candidates": [{"pmid": "7", "doi": None}]}},
    }
    rows = [{"id": "a", "answer": {"pmid": "1"}}, {"id": "b", "answer": None},
            {"id": "x", "error": "timed out"}]
    out = benchmark.score_rows("resolution", rows, cases)
    assert out["counts"] == {"correct": 1, "correct_none": 1}
    assert out["lookup_alone"]["counts"] == {"correct": 1, "false_match": 1}
    assert rows[0]["passed"] is True and "passed" not in rows[2]


def test_totals_separate_errors_and_voids():
    t = benchmark.totals([{"id": "a"}, {"id": "b", "error": "x"}, {"id": "c", "voided": True},
                          {"id": "d", "cost_usd": 0.5}])
    assert (t["n_cases"], t["n_scored"], t["errors"], t["voided"], t["cost_usd"]) == (4, 2, ["b"], ["c"], 0.5)


# ── the run log ─────────────────────────────────────────────────────────────


def test_a_run_file_is_never_overwritten_and_the_index_is_rebuilt(tmp_path, monkeypatch):
    monkeypatch.setattr(benchmark, "RUNS", tmp_path)
    monkeypatch.setattr(benchmark, "INDEX", tmp_path / "README.md")
    record = {"date": "2026-12-03", "set": "resolution", "tier": "l4", "variant": "skill",
              "provenance": {"commit": "abc"}, "n_scored": 1, "n_cases": 1, "voided": [], "errors": [],
              "cost_usd": 0.1, "metrics": {"precision": 1, "recall": 1, "f1": 1, "false_match_rate": 0}}
    first = benchmark.write_run(record)
    second = benchmark.write_run(record)
    assert first != second and first.exists() and second.exists()
    index = (tmp_path / "README.md").read_text()
    assert first.name in index and second.name in index


def test_a_skill_case_that_raises_is_a_row_not_a_crash(monkeypatch):
    cases = {
        "a": {"id": "a", "citation": "x", "gold": None, "stratum": "null-candidates",
              "baseline": {"candidates": []}},
        "b": {"id": "b", "citation": "y", "gold": None, "stratum": "null-candidates",
              "baseline": {"candidates": []}},
    }
    monkeypatch.setattr(benchmark, "load_cases", lambda *a, **k: cases)

    def fake_run_case(set_name, case, **kwargs):
        if case["id"] == "a":
            raise RuntimeError("boom")
        return {"id": case["id"], "answer": None}

    monkeypatch.setattr(benchmark, "run_case", fake_run_case)
    code = benchmark.main(["--set", "resolution", "--variant", "skill", "--no-log", "-j", "1"])
    assert code == 0


def test_committed_runs_have_every_required_key():
    for f in sorted(benchmark.RUNS.glob("*.json")):
        run = json.loads(f.read_text())
        assert set(run) >= benchmark.REQUIRED_RUN_KEYS, f.name


def test_a_stored_pdf_with_no_text_file_is_not_text_on_disk(tmp_path):
    put_record(tmp_path, {"pmid": "111"}, "unpaywall", local_source={"kind": "pdf", "path": "x.pdf"})
    assert benchmark.observe_store(tmp_path, CASE)["text_on_disk"] is False


def test_a_pdf_with_text_and_a_parsed_jats_are_text_on_disk(tmp_path):
    put_record(tmp_path, {"pmid": "111"}, "unpaywall", local_source={"kind": "pdf", "text_file": "x.md"})
    assert benchmark.observe_store(tmp_path, CASE)["text_on_disk"] is True
    other = tmp_path / "b"
    other.mkdir()
    put_record(other, {"pmid": "111"}, "europepmc", local_source={"kind": "jats"})
    assert benchmark.observe_store(other, CASE)["text_on_disk"] is True


def test_case_globs_can_be_listed_with_commas():
    """A sample that no single glob describes can still be one logged run."""
    one = benchmark.load_cases("resolution", "l4", "res-0001")
    listed = benchmark.load_cases("resolution", "l4", "res-0001, res-0020,res-99*")
    assert list(one) == ["res-0001"]
    assert sorted(listed) == ["res-0001", "res-0020"]
