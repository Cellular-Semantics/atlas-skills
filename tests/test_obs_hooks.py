"""The remote-h5ad-obs hook, run the way the harness runs it.

JSON on stdin, the exit code read back: 2 sends stderr to the model, 0 waves
the call through. The checker is the installed `h5ad-obs` (CI's main venv, or
`packages/h5ad-obs/.venv` under dev.sh), so the hook is exercised end to end
without uvx or the network.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

HOOK = (Path(__file__).resolve().parent.parent / "plugins" / "remote-h5ad-obs" / "hooks"
        / "check_obs_output.py")
LOCAL = Path(sys.executable).parent / "h5ad-obs"
needs_checker = pytest.mark.skipif(not LOCAL.exists(), reason="h5ad-obs is not installed here")


def run(payload, **env: str):
    body = payload if isinstance(payload, str) else json.dumps(payload)
    return subprocess.run([sys.executable, str(HOOK)], input=body, capture_output=True,
                          text=True, env={"PATH": "/usr/bin:/bin",
                                          "H5AD_OBS_BIN": str(LOCAL), **env})


def write_of(path: Path) -> dict:
    return {"tool_name": "Write", "tool_input": {"file_path": str(path)}}


def bash_in(cwd: Path, command: str) -> dict:
    return {"tool_name": "Bash", "cwd": str(cwd), "tool_input": {"command": command}}


GOOD = "cell_id\tcell_type\nc1\tT\nc2\tB\n"
NO_IDS = "cell_type\tdonor\nT\td1\nB\td2\n"
PIN = ('uvx --from "h5ad-obs[parquet] @ https://github.com/Cellular-Semantics/atlas-skills/'
       'archive/refs/tags/pkg-h5ad-obs--v0.5.1.tar.gz#subdirectory=packages/h5ad-obs" ')


# --- verdicts ----------------------------------------------------------------------

@needs_checker
def test_a_good_obs_table_passes_quietly(tmp_path):
    path = tmp_path / "obs.tsv"
    path.write_text(GOOD)
    result = run(write_of(path))
    assert result.returncode == 0, result.stderr
    assert result.stderr == "" and result.stdout == ""


@needs_checker
def test_a_table_without_cell_ids_is_flagged_with_the_fix(tmp_path):
    path = tmp_path / "obs_subset.tsv"
    path.write_text(NO_IDS)
    result = run(write_of(path))
    assert result.returncode == 2
    assert "missing_cell_id" in result.stderr
    assert "index=True" in result.stderr


@needs_checker
def test_repeated_ids_are_flagged(tmp_path):
    path = tmp_path / "obs.tsv"
    path.write_text("cell_id\tcell_type\nc1\tT\nc1\tB\n")
    result = run(write_of(path))
    assert result.returncode == 2 and "duplicate_cell_id" in result.stderr


@needs_checker
def test_a_broken_profile_is_flagged(tmp_path):
    path = tmp_path / "profile.json"
    path.write_text(json.dumps({"profile_format": 1, "source": "x", "source_kind": "local-table",
                                "n_rows": 2, "n_scanned": 2, "n_columns": 3, "columns": []}))
    result = run(write_of(path))
    assert result.returncode == 2
    assert "n_columns_mismatch" in result.stderr


# --- what a Bash command produces --------------------------------------------------

@needs_checker
def test_an_h5ad_obs_read_is_checked_at_its_out_path(tmp_path):
    (tmp_path / "cells.tsv").write_text(NO_IDS)          # no `obs` in the name
    cmd = PIN + "h5ad-obs https://x/y.h5ad --format tsv --out cells.tsv --block-size 0.25"
    result = run(bash_in(tmp_path, cmd))
    assert result.returncode == 2 and "cells.tsv: missing_cell_id" in result.stderr


@needs_checker
def test_an_h5ad_obs_read_without_out_is_checked_at_the_default(tmp_path):
    (tmp_path / "obs.csv").write_text(NO_IDS.replace("\t", ","))
    result = run(bash_in(tmp_path, PIN + "h5ad-obs https://x/y.h5ad --format csv"))
    assert result.returncode == 2 and "obs.csv: missing_cell_id" in result.stderr


@needs_checker
def test_a_profile_redirected_to_a_file_is_checked(tmp_path):
    (tmp_path / "p.json").write_text('{"profile_format": 1, ')
    result = run(bash_in(tmp_path, PIN + "h5ad-obs obs.parquet --profile json > p.json"))
    assert result.returncode == 2 and "not_json" in result.stderr


@needs_checker
def test_a_script_writing_an_obs_file_is_checked(tmp_path):
    (tmp_path / "t_obs.tsv").write_text(NO_IDS)
    cmd = "python -c \"import pandas as pd; df.to_csv('t_obs.tsv', sep='\\t', index=False)\""
    result = run(bash_in(tmp_path, cmd))
    assert result.returncode == 2 and "missing_cell_id" in result.stderr


@needs_checker
def test_a_check_command_is_not_checked_again(tmp_path):
    (tmp_path / "obs.tsv").write_text(NO_IDS)
    result = run(bash_in(tmp_path, PIN + "h5ad-obs obs.tsv --check"))
    assert result.returncode == 0 and result.stderr == ""


# --- scope ---------------------------------------------------------------------------

@pytest.mark.parametrize("name", ["counts.csv", "genes.tsv", "observations.csv",
                                  "robust.parquet", "notes.md"])
def test_files_that_are_not_obs_tables_are_left_alone(tmp_path, name):
    path = tmp_path / name
    path.write_text(NO_IDS)
    result = run(write_of(path), H5AD_OBS_BIN="/nonexistent")
    assert result.returncode == 0 and result.stderr == ""


def test_json_that_is_not_a_profile_is_left_alone(tmp_path):
    path = tmp_path / "picks.json"
    path.write_text(json.dumps({"picks": {"cell_type": ["x"]}}))
    result = run(write_of(path), H5AD_OBS_BIN="/nonexistent")
    assert result.returncode == 0 and result.stderr == ""


def test_an_h5ad_obs_command_that_writes_nothing_is_left_alone(tmp_path):
    for cmd in ("h5ad-obs https://x/y.h5ad --list-columns", "h5ad-obs --schema profile",
                "h5ad-obs --version", "h5ad-obs obs.parquet --profile text"):
        result = run(bash_in(tmp_path, PIN + cmd), H5AD_OBS_BIN="/nonexistent")
        assert result.returncode == 0 and result.stderr == "", cmd


def test_a_named_file_that_does_not_exist_is_left_alone(tmp_path):
    result = run(bash_in(tmp_path, PIN + "h5ad-obs https://x/gone.h5ad --out obs.parquet"),
                 H5AD_OBS_BIN="/nonexistent")
    assert result.returncode == 0 and result.stderr == ""


# --- failing open, and saying so -----------------------------------------------------

def test_a_checker_that_cannot_run_says_unchecked_to_the_model(tmp_path):
    path = tmp_path / "obs.tsv"
    path.write_text(NO_IDS)
    result = run(write_of(path), H5AD_OBS_BIN="/nonexistent/h5ad-obs")
    assert result.returncode == 0
    assert "unchecked" in result.stderr
    context = json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]
    assert "unchecked" in context


def test_a_checker_that_fails_without_a_verdict_is_not_a_verdict(tmp_path):
    """uvx and argparse exit non-zero too; only the check's own JSON counts."""
    fake = tmp_path / "fake-h5ad-obs"
    fake.write_text("#!/bin/sh\necho 'error: no such option' >&2\nexit 2\n")
    fake.chmod(0o755)
    path = tmp_path / "obs.tsv"
    path.write_text(NO_IDS)
    result = run(write_of(path), H5AD_OBS_BIN=str(fake))
    assert result.returncode == 0 and "unchecked" in result.stderr


@pytest.mark.parametrize(
    "payload",
    ["", "not json at all", "[]", "{}", '{"tool_input": {}}', '{"tool_input": null}',
     '{"tool_input": {"command": 3}}'],
)
def test_malformed_input_never_blocks(payload):
    assert run(payload, H5AD_OBS_BIN="/nonexistent").returncode == 0


# --- the manifest ---------------------------------------------------------------------

def test_the_manifest_runs_the_hook_after_writes_and_shell_commands():
    manifest = json.loads((HOOK.parent / "hooks.json").read_text())
    assert set(manifest["hooks"]) == {"PostToolUse"}
    (entry,) = manifest["hooks"]["PostToolUse"]
    assert set(entry["matcher"].split("|")) == {"Write", "Edit", "MultiEdit", "Bash"}
    (hook,) = entry["hooks"]
    assert hook["command"] == 'python3 "${CLAUDE_PLUGIN_ROOT}/hooks/check_obs_output.py"'


def test_the_hook_pins_the_same_release_as_the_skill():
    skill = (HOOK.parent.parent / "skills" / "remote-h5ad-obs" / "SKILL.md").read_text()
    pin = next(line for line in HOOK.read_text().splitlines() if line.startswith("PACKAGE ="))
    tag = pin.split("refs/tags/")[1].split(".tar.gz")[0]
    assert f"refs/tags/{tag}.tar.gz" in skill
