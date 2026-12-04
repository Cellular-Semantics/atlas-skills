"""The spatial-cell-positions hooks, run the way the harness runs them.

The checks themselves (spec rules, column names, the validator) are tested in
packages/cell-positions. Here, only the shims' contract: which tool calls they
act on, and the exit code and message for each outcome. ``CELL_POSITIONS_BIN``
points the check hooks at a fake CLI that prints a canned result, so these run
without the package; one test uses the real CLI when it is installed.
"""

from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

HOOKS = Path(__file__).resolve().parent.parent / "plugins" / "spatial-cell-positions" / "hooks"
DENY = HOOKS / "deny_output_write.py"
CHECK_SPEC = HOOKS / "check_spec.py"
CHECK_OUTPUT = HOOKS / "check_output.py"


def run(script: Path, payload, env: dict[str, str] | None = None):
    body = payload if isinstance(payload, str) else json.dumps(payload)
    return subprocess.run([sys.executable, str(script)], input=body, capture_output=True, text=True,
                          env={"PATH": "/usr/bin:/bin", **(env or {})})


def fake_cli(tmp_path: Path, stdout: dict, code: int) -> str:
    """A stand-in for `cell-positions` that prints one JSON result and exits."""
    p = tmp_path / "fake-cell-positions"
    p.write_text(f"#!{sys.executable}\nimport sys\nprint({json.dumps(json.dumps(stdout))})\nsys.exit({code})\n")
    p.chmod(p.stat().st_mode | stat.S_IEXEC)
    return str(p)


# -- the output-write ban ----------------------------------------------------


@pytest.fixture
def dataset_dir(tmp_path):
    d = tmp_path / "datasets" / "x"
    d.mkdir(parents=True)
    (d / "spec.json").write_text("{}")
    return d


def test_a_write_to_a_converted_h5ad_is_denied():
    r = run(DENY, {"tool_name": "Write", "tool_input": {"file_path": "/p/datasets/data/converted/x.h5ad"}})
    assert r.returncode == 2
    assert "cell-positions convert" in r.stderr


def test_a_write_to_a_dataset_manifest_is_denied(dataset_dir):
    r = run(DENY, {"tool_name": "Edit", "tool_input": {"file_path": str(dataset_dir / "manifest.json")}})
    assert r.returncode == 2


def test_a_manifest_without_a_spec_beside_it_is_not_protected(tmp_path):
    r = run(DENY, {"tool_name": "Write", "tool_input": {"file_path": str(tmp_path / "manifest.json")}})
    assert r.returncode == 0


def test_writing_the_spec_is_allowed(dataset_dir):
    r = run(DENY, {"tool_name": "Write", "tool_input": {"file_path": str(dataset_dir / "spec.json")}})
    assert r.returncode == 0


@pytest.mark.parametrize("command", [
    "python -c \"import anndata as ad; a=ad.read_h5ad('x.h5ad'); a.write_h5ad('data/converted/x.h5ad')\"",
    "cp /tmp/edited.h5ad datasets/data/converted/x.h5ad",
    "echo '{}' > datasets/x/manifest.json",
    "python - <<'EOF'\nimport json; json.dump({}, open('datasets/x/manifest.json','w'))\nEOF",
    "cat new.json | tee datasets/x/manifest.json",
    "sed -i '' 's/a/b/' datasets/x/manifest.json",
    "python -c \"from pathlib import Path; Path('datasets/x/manifest.json').write_text('{}')\"",
])
def test_shell_writes_are_denied(dataset_dir, command):
    r = run(DENY, {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(dataset_dir.parent.parent)})
    assert r.returncode == 2, command


@pytest.mark.parametrize("command", [
    "cell-positions convert datasets/x/spec.json",
    "uvx -q --from pkg cell-positions convert datasets/x/spec.json -o datasets/data/converted/x.h5ad",
    "cell-positions validate datasets/data/converted/x.h5ad",
    "python -c \"import anndata as ad; print(ad.read_h5ad('datasets/data/converted/x.h5ad'))\"",
    "cp datasets/x/manifest.json /tmp/m.json",
    "cat datasets/x/manifest.json",
    "ls datasets/data/converted/x.h5ad",
    # Found in review: reads whose output goes elsewhere were denied.
    "python -c \"import anndata as ad; print(ad.read_h5ad('datasets/data/converted/x.h5ad'))\" 2>&1",
    "jq . datasets/x/manifest.json > /tmp/m.json",
    "python -c \"import json; print(json.dumps(json.load(open('datasets/x/manifest.json'))))\"",
    "python -c \"import json; json.load(open('datasets/x/manifest.json', 'r'))\"",
])
def test_reads_and_the_cli_are_allowed(dataset_dir, command):
    r = run(DENY, {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(dataset_dir.parent.parent)})
    assert r.returncode == 0, (command, r.stderr)


@pytest.mark.parametrize("payload", ["", "not json", "{}", '{"tool_input": null}'])
def test_malformed_input_does_not_block(payload):
    assert run(DENY, payload).returncode == 0
    assert run(CHECK_SPEC, payload).returncode == 0
    assert run(CHECK_OUTPUT, payload).returncode == 0


# -- the spec check ----------------------------------------------------------


def spec_write(path: Path) -> dict:
    return {"tool_name": "Write", "tool_input": {"file_path": str(path)}}


def test_a_spec_with_problems_is_sent_back(tmp_path):
    spec = tmp_path / "spec.json"
    spec.write_text(json.dumps({"spec_version": "0.1"}))
    bin_ = fake_cli(tmp_path, {"ok": False, "problems": ["source 'cells' has no column 'y_sectoin'"], "unchecked": []}, 2)
    r = run(CHECK_SPEC, spec_write(spec), {"CELL_POSITIONS_BIN": bin_})
    assert r.returncode == 2
    assert "y_sectoin" in r.stderr


def test_a_good_spec_passes_and_unchecked_columns_are_said(tmp_path):
    spec = tmp_path / "spec.json"
    spec.write_text(json.dumps({"spec_version": "0.1"}))
    bin_ = fake_cli(tmp_path, {"ok": True, "problems": [], "unchecked": ["source 'cells': not on disk"]}, 0)
    r = run(CHECK_SPEC, spec_write(spec), {"CELL_POSITIONS_BIN": bin_})
    assert r.returncode == 0
    assert "not on disk" in json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"]


def test_only_specs_are_checked(tmp_path):
    other = tmp_path / "spec.json"
    other.write_text(json.dumps({"not": "a spec"}))
    bin_ = fake_cli(tmp_path, {"ok": False, "problems": ["x"]}, 2)
    assert run(CHECK_SPEC, spec_write(other), {"CELL_POSITIONS_BIN": bin_}).returncode == 0
    assert run(CHECK_SPEC, spec_write(tmp_path / "notes.json"), {"CELL_POSITIONS_BIN": bin_}).returncode == 0


def test_an_unresolved_assumption_is_context_not_an_error(tmp_path):
    spec = tmp_path / "spec.json"
    spec.write_text(json.dumps({"spec_version": "0.1"}))
    bin_ = fake_cli(tmp_path, {"ok": True, "problems": [], "unchecked": [],
                               "unresolved": ["assumptions/0 (units) is unresolved: mm or µm?"]}, 0)
    r = run(CHECK_SPEC, spec_write(spec), {"CELL_POSITIONS_BIN": bin_})
    assert r.returncode == 0
    assert "convert will refuse" in json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"]


@pytest.mark.parametrize("command, checked", [
    ("cat datasets/x/spec.json", False),
    ("cell-positions check-spec datasets/x/spec.json --columns", False),
    ("cell-positions convert datasets/x/spec.json", False),
    ("cp /tmp/draft.json datasets/x/spec.json", True),
    ("jq '.dataset.id=\"x\"' old.json > datasets/x/spec.json", True),
])
def test_bash_is_checked_only_when_it_writes_a_spec(tmp_path, command, checked):
    d = tmp_path / "datasets" / "x"
    d.mkdir(parents=True)
    (d / "spec.json").write_text(json.dumps({"spec_version": "0.1"}))
    bin_ = fake_cli(tmp_path, {"ok": False, "problems": ["bad"], "unchecked": []}, 2)
    payload = {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(tmp_path)}
    assert run(CHECK_SPEC, payload, {"CELL_POSITIONS_BIN": bin_}).returncode == (2 if checked else 0)


def test_a_spec_checker_that_cannot_run_says_so(tmp_path):
    spec = tmp_path / "spec.json"
    spec.write_text(json.dumps({"spec_version": "0.1"}))
    r = run(CHECK_SPEC, spec_write(spec), {"CELL_POSITIONS_BIN": str(tmp_path / "missing")})
    assert r.returncode == 0
    assert "unchecked" in r.stdout


REAL_CLI = shutil.which("cell-positions", path=str(Path(sys.executable).parent)) or shutil.which("cell-positions")


@pytest.mark.skipif(not REAL_CLI, reason="cell-positions not installed in this environment")
def test_real_cli_flags_an_invented_column(tmp_path):
    root = tmp_path / "datasets" / "data"
    root.mkdir(parents=True)
    (root / "cells.csv").write_text("cell_label,donor,section,x,y,label\n1,d,s,1.0,2.0,0001 A\n")
    spec = {
        "spec_version": "0.1",
        "dataset": {"id": "t", "title": "t", "species": "NCBITaxon:10090", "taxonomy_id": "T"},
        "sources": {"cells": {"path": "cells.csv"}},
        "cell_id": {"source": "cells", "column": "cell_label"},
        "specimen_id": {"source": "cells", "column": "donor"},
        "section_id": {"source": "cells", "column": "section"},
        "spatial": {"source": "cells", "columns": ["x", "why"], "unit": "mm"},
        "accession": {"source": "cells", "method": "label_prefix", "column": "label", "level": "cluster"},
        "taxonomy": {"membership": {"path": "m.csv"}, "terms": {"path": "t.csv"}},
        "assumptions": [],
    }
    d = tmp_path / "datasets" / "t"
    d.mkdir()
    (d / "spec.json").write_text(json.dumps(spec))
    payload = {**spec_write(d / "spec.json"), "cwd": str(tmp_path)}  # datasets/data under the session cwd
    r = run(CHECK_SPEC, payload, {"CELL_POSITIONS_BIN": REAL_CLI, "PATH": os.environ["PATH"]})
    assert r.returncode == 2
    assert "'why'" in r.stderr


# -- the output check --------------------------------------------------------


def convert_call(h5ad: str) -> dict:
    return {"tool_name": "Bash",
            "tool_input": {"command": "cell-positions convert datasets/x/spec.json"},
            "tool_response": {"stdout": json.dumps({"ok": True, "h5ad": h5ad}), "stderr": ""}}


def test_a_failing_output_is_sent_back(tmp_path):
    report = {"ok": False, "checks": [{"id": "ccf.roundtrip", "status": "fail", "message": "agrees for 5.2% of cells"}]}
    r = run(CHECK_OUTPUT, convert_call("x.h5ad"), {"CELL_POSITIONS_BIN": fake_cli(tmp_path, report, 2)})
    assert r.returncode == 2
    assert "ccf.roundtrip" in r.stderr and "Do not report" in r.stderr


def test_a_passing_output_is_quiet(tmp_path):
    report = {"ok": True, "checks": [{"id": "ccf.roundtrip", "status": "pass", "message": "94%"}]}
    r = run(CHECK_OUTPUT, convert_call("x.h5ad"), {"CELL_POSITIONS_BIN": fake_cli(tmp_path, report, 0)})
    assert r.returncode == 0 and r.stderr == "" and r.stdout == ""


def test_unchecked_is_not_silent(tmp_path):
    report = {"ok": True, "checks": [{"id": "ccf.bounds", "status": "unchecked", "message": "volume not on disk"}]}
    r = run(CHECK_OUTPUT, convert_call("x.h5ad"), {"CELL_POSITIONS_BIN": fake_cli(tmp_path, report, 0)})
    assert r.returncode == 0 and "volume not on disk" in r.stdout


@pytest.mark.parametrize("command", [
    "CELL_POSITIONS_DATA=/scratch/abc cell-positions convert datasets/x/spec.json",
    "cell-positions convert datasets/x/spec.json --data-root /scratch/abc",
    "export CELL_POSITIONS_DATA=/scratch/abc && cell-positions convert datasets/x/spec.json",
])
def test_validate_reads_the_root_convert_read(tmp_path, command):
    """Found in review: an inline root was dropped, so validate looked under the
    default root, found no references, and passed everything as unchecked."""
    argv_log = tmp_path / "argv.json"
    p = tmp_path / "echo-cli"
    p.write_text(f"#!{sys.executable}\nimport json, sys\n"
                 f"open({str(argv_log)!r}, 'w').write(json.dumps(sys.argv))\n"
                 "print(json.dumps({'ok': True, 'checks': []}))\n")
    p.chmod(p.stat().st_mode | stat.S_IEXEC)
    call = convert_call("/scratch/abc/converted/x.h5ad")
    call["tool_input"]["command"] = command
    assert run(CHECK_OUTPUT, call, {"CELL_POSITIONS_BIN": str(p)}).returncode == 0
    argv = json.loads(argv_log.read_text())
    assert argv[argv.index("--data-root") + 1] == "/scratch/abc"


def test_other_commands_and_failed_converts_are_ignored(tmp_path):
    bin_ = fake_cli(tmp_path, {"ok": False, "checks": [{"id": "x", "status": "fail", "message": "m"}]}, 2)
    other = {"tool_name": "Bash", "tool_input": {"command": "ls"}, "tool_response": {"stdout": "{}"}}
    failed = convert_call("x.h5ad")
    failed["tool_response"]["stdout"] = json.dumps({"ok": False, "error": "spec has problems"})
    assert run(CHECK_OUTPUT, other, {"CELL_POSITIONS_BIN": bin_}).returncode == 0
    assert run(CHECK_OUTPUT, failed, {"CELL_POSITIONS_BIN": bin_}).returncode == 0


def test_the_manifest_wires_each_script_to_its_event():
    manifest = json.loads((HOOKS / "hooks.json").read_text())["hooks"]
    pre = [h["command"] for m in manifest["PreToolUse"] for h in m["hooks"]]
    post = {m["matcher"]: [h["command"] for h in m["hooks"]] for m in manifest["PostToolUse"]}
    assert any("deny_output_write.py" in c for c in pre)
    assert any("check_spec.py" in c for c in post["Write|Edit|MultiEdit|Bash"])
    assert any("check_evidence.py" in c for c in post["Write|Edit|MultiEdit|Bash"])
    assert any("check_output.py" in c for c in post["Bash"])
    for event in manifest.values():
        for m in event:
            for h in m["hooks"]:
                name = h["command"].split("/hooks/")[1].rstrip('"')
                assert (HOOKS / name).is_file(), name


# -- the evidence check -------------------------------------------------------

CHECK_EVIDENCE = HOOKS / "check_evidence.py"


def test_evidence_with_problems_is_sent_back(tmp_path):
    f = tmp_path / "claims.colocation-evidence.json"
    f.write_text("[]")
    bin_ = fake_cli(tmp_path, {"ok": False, "problems": ["record 0: contain_a_in_b = 0.42 but the row says 0.39"]}, 2)
    r = run(CHECK_EVIDENCE, spec_write(f), {"CELL_POSITIONS_BIN": bin_})
    assert r.returncode == 2
    assert "0.42" in r.stderr and "relation table" in r.stderr


def test_passing_evidence_and_other_files_are_quiet(tmp_path):
    f = tmp_path / "claims.colocation-evidence.json"
    f.write_text("[]")
    ok = fake_cli(tmp_path, {"ok": True, "problems": []}, 0)
    assert run(CHECK_EVIDENCE, spec_write(f), {"CELL_POSITIONS_BIN": ok}).returncode == 0
    other = tmp_path / "notes.json"
    other.write_text("[]")
    bad = fake_cli(tmp_path, {"ok": False, "problems": ["x"]}, 2)
    assert run(CHECK_EVIDENCE, spec_write(other), {"CELL_POSITIONS_BIN": bad}).returncode == 0
    read = {"tool_name": "Bash", "tool_input": {"command": f"cat {f}"}, "cwd": str(tmp_path)}
    assert run(CHECK_EVIDENCE, read, {"CELL_POSITIONS_BIN": bad}).returncode == 0


def test_an_evidence_checker_that_cannot_run_says_so(tmp_path):
    f = tmp_path / "claims.colocation-evidence.json"
    f.write_text("[]")
    r = run(CHECK_EVIDENCE, spec_write(f), {"CELL_POSITIONS_BIN": str(tmp_path / "missing")})
    assert r.returncode == 0 and "unchecked" in r.stdout
