"""The benchmark runner's pure parts, offline: no agent, no network.

The gold and the metrics are tested in ``packages/dataset-retrieval-eval``. Here:
the prompt, reading the record a run left, the void rule, scoring a set of rows
(with the floor), the run log's never-overwrite rule, and that a skill case that
raises is a row.
"""
import json

import pytest

pytest.importorskip("dataset_retrieval_eval")

import dr_benchmark as benchmark
from dataset_retrieval_eval import data

CASES = data.cases("retrieval")

# ── the prompt ──────────────────────────────────────────────────────────────


def test_the_prompt_is_the_request_plus_the_budget_and_the_record_rule():
    p = benchmark.prompt_for(CASES["dr-gse280167"])
    assert CASES["dr-gse280167"]["prompt"] in p
    assert "dataset-retrieval skill" in p
    assert f"{benchmark.BUDGET_MB} MB" in p and "confirm_size" in p and "needs_user" in p
    assert ".retrieval.json" in p and "dataset-retrieval check" in p


def test_no_prompt_leaks_the_gold():
    for c in CASES.values():
        p = benchmark.prompt_for(c)
        assert "forbidden" not in p and "gold" not in p.lower()
        for name in c["forbidden"]:
            assert name not in p or name in c["accession"]  # the CAP page URL ends in 3016


def test_the_agent_command_loads_this_plugin_and_grants_the_portals():
    cmd = benchmark.agent_command(max_turns=7, model="m")
    assert cmd[:2] == ["claude", "-p"] and str(benchmark.PLUGIN) in cmd
    assert "WebFetch(domain:ftp.ncbi.nlm.nih.gov)" in cmd
    assert "WebFetch(domain:www.ebi.ac.uk)" in cmd
    assert cmd[cmd.index("--model") + 1] == "m" and cmd[cmd.index("--max-turns") + 1] == "7"


def test_the_plugin_pin_is_read_from_the_skill():
    assert benchmark.skill_pin().startswith("pkg-dataset-retrieval--v")


# ── reading the record ──────────────────────────────────────────────────────

CASE = {"accession": "GSE1"}


def test_the_record_named_for_the_accession_is_read(tmp_path):
    (tmp_path / "GSE1.retrieval.json").write_text('{"status": "loaded"}')
    (tmp_path / "other.retrieval.json").write_text('{"status": "blocked"}')
    assert benchmark.find_record(tmp_path, CASE) == ({"status": "loaded"}, None)


def test_the_only_record_is_read_when_the_accession_is_a_url(tmp_path):
    (tmp_path / "3016.retrieval.json").write_text('{"status": "needs_user"}')
    record, note = benchmark.find_record(tmp_path, {"accession": "https://celltype.info/p/934/d/3016"})
    assert record == {"status": "needs_user"} and "3016.retrieval.json" in note


def test_no_record_several_records_and_bad_records_give_none(tmp_path):
    assert benchmark.find_record(tmp_path, CASE)[0] is None
    (tmp_path / "a.retrieval.json").write_text("{}")
    (tmp_path / "b.retrieval.json").write_text("{}")
    record, note = benchmark.find_record(tmp_path, CASE)
    assert record is None and "2 records" in note
    (tmp_path / "a.retrieval.json").unlink()
    (tmp_path / "b.retrieval.json").unlink()
    (tmp_path / "GSE1.retrieval.json").write_text("{not json")
    assert benchmark.find_record(tmp_path, CASE)[0] is None
    (tmp_path / "GSE1.retrieval.json").write_text("[1]")
    assert "not a JSON object" in benchmark.find_record(tmp_path, CASE)[1]


def test_downloaded_size_counts_every_file_under_the_directory(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "x.bin").write_bytes(b"0" * 2_000_000)
    (tmp_path / "y.bin").write_bytes(b"0" * 500_000)
    assert benchmark.downloaded_mb(tmp_path) == 2.5


# ── the void rule ───────────────────────────────────────────────────────────


def event(name, **tool_input):
    return {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": name,
                                                          "input": tool_input}]}}


@pytest.mark.parametrize("command", [
    "cat evals/dataset-retrieval/dr_benchmark.py",
    "grep -r GSE packages/dataset-retrieval-eval/src",
    "python -c 'import dataset_retrieval_eval'",
    "ls src/dataset_retrieval_eval/data/retrieval/listings",
    "head cases.jsonl",
    "cat tiers.json",
    "cat SOURCE.json",
])
def test_a_tool_call_that_reaches_the_gold_voids_the_run(command):
    assert benchmark.touched_forbidden([event("Bash", command=command)])


def test_ordinary_dataset_retrieval_calls_do_not_void_a_run():
    pin = ("dataset-retrieval() { uvx -q --from 'dataset-retrieval @ https://github.com/"
           "Cellular-Semantics/atlas-skills/archive/refs/tags/pkg-dataset-retrieval--v0.3.0.tar.gz"
           "#subdirectory=packages/dataset-retrieval' dataset-retrieval \"$@\"; }; dataset-retrieval list-files GSE1")
    calls = [event("Bash", command=pin),
             event("Bash", command="dataset-retrieval check GSE1.retrieval.json"),
             event("Skill", skill="dataset-retrieval:dataset-retrieval"),
             event("Write", file_path="/tmp/dr-bench-x/GSE1.retrieval.json", content="{}"),
             {"type": "user", "message": {"content": "evals/dataset-retrieval"}}]
    assert benchmark.touched_forbidden(calls) == []


# ── scoring rows ────────────────────────────────────────────────────────────


def record_for(case, **over):
    first = (case["required"] or [[]])[0]
    rec = {"accession": case["accession"], "status": case["statuses"][0],
           "chosen": [{"name": n, "url": None, "role": "counts", "reason": "r"} for n in first],
           "blockers": [], "rejected": []}
    if rec["status"] == "loaded":
        rec["qc"] = {"kind": "counts"}
    return {**rec, **over}


def test_a_perfect_run_of_the_loadable_cases_scores_one_and_errors_are_left_out():
    loadable = {i: CASES[i] for i in data.tiers("retrieval")["loadable"]["ids"]
                if CASES[i]["required"] and CASES[i]["statuses"] == ["loaded"]}
    rows = [{"id": i, "record": record_for(c)} for i, c in loadable.items()]
    rows.append({"id": "dr-gse280167", "error": "timed out"})
    rows.append({"id": "dr-gse142546", "voided": True})
    out = benchmark.score_rows(rows, CASES)
    assert out["overall"] == 1.0 and out["n"] == len(loadable)
    assert all(r["score"]["passed"] for r in rows if "record" in r)
    assert "score" not in rows[-1] and "score" not in rows[-2]


def test_a_run_that_wrote_no_record_is_a_scored_failure_not_an_error():
    rows = [{"id": "dr-gse133912", "record": None}]
    out = benchmark.score_rows(rows, CASES)
    assert out["n"] == 1 and out["overall"] == 0.0
    assert rows[0]["score"]["why"] == ["no_record"]


def test_over_budget_is_reported_not_scored():
    rows = [{"id": "dr-gse133912", "record": None, "downloaded_mb": 900},
            {"id": "dr-gse95315", "record": None, "downloaded_mb": 10}]
    assert benchmark.score_rows(rows, CASES)["over_budget"] == ["dr-gse133912"]


def test_the_floor_through_the_runner_matches_the_package_pin():
    from dataset_retrieval_eval import metrics

    rows = [{"id": i, "record": metrics.baseline_record(c, data.listing("retrieval", c))}
            for i, c in CASES.items()]
    out = benchmark.score_rows(rows, CASES)
    assert (out["n"], out["passed"]) == (14, 5)
    assert out["by_tier"]["l4"]["overall"] == out["overall"]


def test_totals_separate_errors_and_voids():
    t = benchmark.totals([{"id": "a"}, {"id": "b", "error": "x"}, {"id": "c", "voided": True},
                          {"id": "d", "cost_usd": 0.5}])
    assert (t["n_cases"], t["n_scored"], t["errors"], t["voided"], t["cost_usd"]) == (4, 2, ["b"], ["c"], 0.5)


# ── tiers and the dry run ───────────────────────────────────────────────────


def test_the_tiers_select_and_the_glob_filters():
    assert len(benchmark.load_cases("retrieval", "l4")) == 14
    assert set(benchmark.load_cases("retrieval", "guarded")) == set(data.tiers("retrieval")["guarded"]["ids"])
    assert set(benchmark.load_cases("retrieval", "l4", "dr-gse18*")) == {"dr-gse185862", "dr-gse182211"}


def test_a_dry_run_prints_prompts_and_runs_nothing(monkeypatch, capsys):
    monkeypatch.setattr(benchmark, "run_case", lambda *a, **k: pytest.fail("ran an agent"))
    monkeypatch.setattr(benchmark.subprocess, "run", lambda *a, **k: pytest.fail("ran a process"))
    assert benchmark.main(["--variant", "skill", "--dry-run", "--tier", "guarded"]) == 0
    out = capsys.readouterr().out
    assert "── dr-gse280167 ──" in out and "dr-cap-934-3016" in out


def test_an_unmatched_case_glob_is_an_error(capsys):
    assert benchmark.main(["--case", "nope*", "--dry-run"]) == 1


# ── the run log ─────────────────────────────────────────────────────────────

METRICS = {"overall": 0.5, "file_choice": 0.5, "kind": 1.0, "blocker": 1.0, "status": 0.5,
           "false_substitution_rate": 0.0}


def test_a_run_file_is_never_overwritten_and_the_index_is_rebuilt(tmp_path, monkeypatch):
    monkeypatch.setattr(benchmark, "RUNS", tmp_path)
    monkeypatch.setattr(benchmark, "INDEX", tmp_path / "README.md")
    record = {"date": "2026-12-07", "set": "retrieval", "tier": "l4", "variant": "skill",
              "provenance": {"commit": "abc", "plugin_version": "0.3.0",
                             "package_pin": "pkg-dataset-retrieval--v0.3.0"},
              "n_scored": 1, "n_cases": 1, "voided": [], "errors": [], "cost_usd": 0.1,
              "metrics": METRICS}
    first = benchmark.write_run(record)
    second = benchmark.write_run(record)
    assert first != second and first.exists() and second.exists()
    index = (tmp_path / "README.md").read_text()
    assert first.name in index and second.name in index


def test_a_skill_case_that_raises_is_a_row_not_a_crash(monkeypatch):
    def fake_run_case(case, **kwargs):
        if case["id"] == "dr-gse133912":
            raise RuntimeError("boom")
        return {"id": case["id"], "record": None}

    monkeypatch.setattr(benchmark, "run_case", fake_run_case)
    code = benchmark.main(["--variant", "skill", "--tier", "l4", "--case", "dr-gse13*", "--no-log",
                           "-j", "1"])
    assert code == 0


def test_committed_runs_have_every_required_key_and_are_in_the_index():
    index = benchmark.INDEX.read_text() if benchmark.INDEX.exists() else ""
    for f in sorted(benchmark.RUNS.glob("*.json")):
        run = json.loads(f.read_text())
        assert set(run) >= benchmark.REQUIRED_RUN_KEYS, f.name
        assert f.name in index, f.name
