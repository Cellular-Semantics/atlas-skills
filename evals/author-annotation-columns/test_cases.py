"""Unit tests for the accuracy benchmark's own supporting code (gold-set
provenance, pick recovery, the picks cache, infrastructure-stop classification): free and
offline.

The behaviour cases themselves -- what a good or bad answer to each one looks
like -- now ship with the plugin as `claude plugin eval` cases, in
`plugins/author-annotation-columns/evals/behaviour/`. Their graders are
exercised the same both-directions way in `test_behaviour_cases.py`.
"""
from __future__ import annotations

import json
import pathlib
import subprocess

import pytest

# --- the committed profile fixtures -----------------------------------------

def test_every_manifest_dataset_has_a_committed_profile():
    """Re-scoring the picker must need no network. A missing fixture silently
    turns an offline re-score into a 1.5 GB fetch."""
    import json as _json
    import sys

    import benchmark

    sys.path.insert(0, str(pathlib.Path(__file__).parents[2]
                           / "packages/obs-column-eval/src"))
    from obs_column_eval import full

    prov = _json.loads(benchmark.PROVENANCE.read_text())
    have = {p.stem for p in benchmark.PROFILES.glob("*.txt")}
    assert len(have) == prov["n_datasets"]
    # Every dataset in the test set has a profile, or is absent for a recorded
    # reason -- never by accident. No profile is left over from a dropped one.
    assert set(full()) == have | set(prov["missing"])
    for dsid, reason in prov["missing"].items():
        assert dsid not in have
        assert len(reason) > 20, f"{dsid} is missing with no explanation"


def test_provenance_records_what_captured_the_profiles():
    """A profile with no record of which reader version produced it cannot be
    checked for staleness, and the format is exactly what the picker sees."""
    import json as _json

    import benchmark

    prov = _json.loads(benchmark.PROVENANCE.read_text())
    assert prov["captured_by"].startswith("h5ad-obs ")
    assert prov["captured"] and prov["commit"]
    for dsid, entry in prov["profiles"].items():
        path = benchmark.PROFILES / f"{dsid}.txt"
        assert path.stat().st_size == entry["bytes"], f"{dsid} changed since capture"


def test_provenance_records_the_profile_format():
    """The format, not the package version, says whether a fixture is stale:
    null means captured before h5ad-obs versioned it (0.3.x)."""
    import json as _json

    import benchmark

    prov = _json.loads(benchmark.PROVENANCE.read_text())
    assert "profile_format" in prov
    assert prov["profile_format"] is None or isinstance(prov["profile_format"], int)


@pytest.mark.parametrize(("line", "fmt"), [
    ("h5ad-obs 0.4.0 (profile format 1)", 1),
    ("h5ad-obs 1.2.0 (profile format 12)", 12),
    ("h5ad-obs 0.3.2", None),
])
def test_profile_format_is_read_from_the_version_line(line, fmt):
    import benchmark

    assert benchmark.profile_format(line) == fmt


def _check(monkeypatch, capsys, tmp_path, recorded: dict, installed: str) -> str:
    import benchmark

    prov = tmp_path / "PROVENANCE.json"
    prov.write_text(json.dumps(recorded))
    monkeypatch.setattr(benchmark, "PROVENANCE", prov)
    monkeypatch.setattr(benchmark, "_run", lambda cmd, **kw: subprocess.CompletedProcess(
        cmd, 0, stdout=installed + "\n", stderr=""))
    benchmark.check_profile_provenance()
    return capsys.readouterr().out


def test_a_new_package_release_at_the_same_format_is_not_stale(monkeypatch, capsys, tmp_path):
    out = _check(monkeypatch, capsys, tmp_path,
                 {"captured_by": "h5ad-obs 0.4.0 (profile format 1)", "profile_format": 1},
                 "h5ad-obs 0.4.3 (profile format 1)")
    assert out == ""


def test_unversioned_profiles_are_stale_against_a_versioned_reader(monkeypatch, capsys, tmp_path):
    out = _check(monkeypatch, capsys, tmp_path,
                 {"captured_by": "h5ad-obs 0.3.0", "profile_format": None},
                 "h5ad-obs 0.4.0 (profile format 1)")
    assert "unversioned" in out and "format 1" in out and "--force-profiles" in out


def test_a_format_change_is_stale(monkeypatch, capsys, tmp_path):
    out = _check(monkeypatch, capsys, tmp_path,
                 {"captured_by": "h5ad-obs 0.4.0 (profile format 1)", "profile_format": 1},
                 "h5ad-obs 0.5.0 (profile format 2)")
    assert "format 1" in out and "format 2" in out


def test_profiles_carry_no_picking_instructions():
    """The rules live in the picker agent. A fixture that smuggled guidance in
    would make the benchmark score the prompt, not the agent."""
    import benchmark

    for path in benchmark.PROFILES.glob("*.txt"):
        text = path.read_text().lower()
        for word in ("you are", "do not pick", "rule ", "author-provided"):
            assert word not in text, f"{path.name} contains instruction text: {word!r}"


# --- pulling the picks out of a reply ---------------------------------------

@pytest.mark.parametrize(("label", "reply", "expected"), [
    ("bare", '{"picks": ["a"], "reasoning": "x"}', ["a"]),
    ("fenced", '```json\n{"picks": ["a"], "reasoning": "x"}\n```', ["a"]),
    ("trailing prose", '{"picks": ["a"], "reasoning": "x"}\n\nLet me know if you '
                       'want the counts.', ["a"]),
    ("preamble", 'Here you go:\n{"picks": [], "reasoning": "all constant"}', []),
    ("earlier object", '{"note": 1}\n{"picks": ["b"], "reasoning": "y"}', ["b"]),
])
def test_picks_are_recovered_from_an_untidy_reply(label, reply, expected):
    """A formatting slip is not the behaviour under test. The first attempt used
    a greedy brace-to-brace regex, which spans from the first brace to the last
    in the whole reply -- so a single trailing line swallowed the match and the
    parse failed. That silently cost two datasets on the first full run."""
    import benchmark

    assert benchmark._extract_picks(reply)["picks"] == expected, label


def test_a_reply_with_no_picks_object_is_not_invented():
    import benchmark

    assert benchmark._extract_picks("I could not determine the columns.") is None
    assert benchmark._extract_picks('{"reasoning": "no picks key here"}') is None


def test_every_curated_column_exists_in_the_dataset():
    """The gold set names obs columns; if one is not there, no picker can ever
    match it and the dataset's score is capped below 1 for no reason. Four such
    names were found on the first full run -- all capitalisation slips, now
    corrected on read in `obs_column_eval.curation`. This fails if another
    appears, in the curation or after a profile regeneration."""
    import sys

    sys.path.insert(0, str(pathlib.Path(__file__).parents[2]
                           / "packages/obs-column-eval/src"))
    import benchmark
    from obs_column_eval import full, parse_curation

    curation = parse_curation()
    missing = []
    for dsid in full():
        path = benchmark.PROFILES / f"{dsid}.txt"
        if not path.exists() or dsid not in curation:
            continue
        present = {line.split(" | ")[0]
                   for line in path.read_text().splitlines()[4:] if " | " in line}
        for name in curation[dsid]["columns"]:
            if name not in present:
                near = [c for c in present if c.lower() == name.lower()]
                missing.append(f"{dsid} {name!r}"
                               + (f" (obs has {near[0]!r})" if near else " (no near match)"))
    assert not missing, "curated columns absent from obs:\n  " + "\n  ".join(missing)


# --- the benchmark's CLIs and picks cache ------------------------------------

def test_benchmark_runs_its_clis_from_the_working_tree(monkeypatch):
    """The scorer must match the gold and baselines the run records, which are
    read from the working tree. Editable, so a source edit is not served from a
    stale build."""
    import benchmark

    monkeypatch.delenv("OBS_COLUMN_EVAL_CMD", raising=False)
    cmd = benchmark._cli("OBS_COLUMN_EVAL_CMD", "obs-column-eval", "obs-column-eval")
    assert "--with-editable" in cmd
    path = pathlib.Path(cmd[cmd.index("--with-editable") + 1])
    assert path == pathlib.Path(__file__).resolve().parents[2] / "packages" / "obs-column-eval"
    assert (path / "pyproject.toml").exists()
    assert cmd[-2:] == ["--", "obs-column-eval"]
    assert not any("github.com" in part for part in cmd)


def test_benchmark_cli_override_still_wins(monkeypatch):
    import benchmark

    monkeypatch.setenv("OBS_COLUMN_EVAL_CMD", "some/venv/bin/obs-column-eval --x")
    assert benchmark._cli("OBS_COLUMN_EVAL_CMD", "obs-column-eval", "obs-column-eval") == \
        ["some/venv/bin/obs-column-eval", "--x"]


def test_picker_key_is_version_and_agent_not_scope():
    import benchmark

    local = benchmark.picker_key({"plugin": "author-annotation-columns 0.6.3 (local scope, "
                                            "atlas-skills)", "agent_sha256": "abc"})
    user = benchmark.picker_key({"plugin": "author-annotation-columns 0.6.3 (user scope, "
                                           "atlas-skills)", "agent_sha256": "abc"})
    assert local == user == {"plugin_version": "0.6.3", "agent_sha256": "abc"}


@pytest.mark.parametrize("stored,reused", [
    ({"plugin_version": "0.6.3", "agent_sha256": "abc"}, True),
    ({"plugin_version": "0.6.0", "agent_sha256": "abc"}, False),   # older plugin
    ({"plugin_version": "0.6.3", "agent_sha256": "old"}, False),   # agent edited
    (None, False),                                                 # written before keys
])
def test_a_cached_pick_is_reused_only_from_the_same_picker(tmp_path, monkeypatch,
                                                           stored, reused):
    import benchmark

    monkeypatch.setattr(benchmark, "PICKS_CACHE", tmp_path)
    row = {"dsid": "d1", "picks": ["level1"], "cost_usd": 0.2}
    if stored is not None:
        row["picker"] = stored
    (tmp_path / "d1.json").write_text(json.dumps(row))
    got = benchmark.cached_pick("d1", {"plugin_version": "0.6.3", "agent_sha256": "abc"})
    assert (got is not None) is reused
    if reused:
        assert got["cached"] and got["cost_usd"] == 0.0


# --- infrastructure stops versus regressions ---------------------------------

def test_a_spend_limit_is_classified_as_infrastructure():
    """A harness stop must be distinguishable from a skill regression, or a real
    failure gets buried under noise."""
    import benchmark

    assert benchmark.classify_error("You've hit your monthly spend limit · raise it at ...") \
        == "spend limit"
    assert benchmark.classify_error("API Error: 429 rate limit exceeded") == "rate limit"
    assert benchmark.classify_error("STMN1 is detected in 47% of Tuft Cells") is None


def _agent_event(result: str) -> subprocess.CompletedProcess:
    return subprocess.CompletedProcess(args=[], returncode=0, stdout=json.dumps({
        "is_error": True, "subtype": "error_during_execution", "num_turns": 1,
        "result": result}))


@pytest.mark.parametrize("result, infra", [
    ("You've hit your monthly spend limit", "spend limit"),
    ("The agent refused to pick anything", None),
])
def test_pick_records_an_infrastructure_stop_and_caches_nothing(tmp_path, monkeypatch,
                                                                  result, infra):
    """The guard is only useful if `pick` still applies it: an agent error is named
    as infrastructure or not, is never cached, and always keeps its `error`."""
    import benchmark

    monkeypatch.setattr(benchmark, "PICKS_CACHE", tmp_path / "picks")
    monkeypatch.setattr(benchmark, "_run", lambda cmd, **kw: _agent_event(result))
    row = benchmark.pick("d1", tmp_path / "profile.txt", 10, key={})
    assert row["infra_error"] == infra
    assert row["error"].startswith("agent error (error_during_execution")
    assert not list((tmp_path / "picks").glob("*.json"))
