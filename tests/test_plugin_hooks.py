"""The plugin hooks' contract, exercised the way the harness runs them.

These live at the repo root rather than in a package, because they test the
*plugin* — the scripts under ``plugins/``, invoked as subprocesses with hook
JSON on stdin, which is exactly how Claude Code calls them. A package test
reaching into ``plugins/`` would couple the two in the direction the layout
forbids.

What matters here is the exit code. A hook that exits 2 blocks the tool call
and shows its stderr to the model; one that exits 0 waves it through. Getting
that backwards either wrecks the session or silently disables the check, and
neither shows up anywhere else.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

HOOKS = Path(__file__).resolve().parent.parent / "plugins" / "paper-access" / "hooks"

DENY = HOOKS / "deny_record_write.py"
CHECK_REFS = HOOKS / "check_refs.py"
CHECK_SUPP = HOOKS / "check_supplements.py"


def run(script: Path, payload, env: dict[str, str] | None = None):
    """Invoke a hook the way the harness does: JSON on stdin, read the code."""
    body = payload if isinstance(payload, str) else json.dumps(payload)
    return subprocess.run(
        [sys.executable, str(script)],
        input=body,
        capture_output=True,
        text=True,
        env={"PATH": "/usr/bin:/bin", **(env or {})},
    )


def write_of(path: str) -> dict:
    return {"tool_name": "Write", "tool_input": {"file_path": path}}


# -- the record-write ban ----------------------------------------------


def test_a_write_to_a_record_is_denied():
    result = run(DENY, write_of("/project/papers/10.1038_x/availability.json"))
    assert result.returncode == 2


def test_the_denial_says_what_to_do_instead():
    """A bare refusal would leave the model guessing; the alternatives are the
    whole point of the message."""
    result = run(DENY, write_of("/x/availability.json"))
    assert "paper-access adopt" in result.stderr
    assert "paper-access note" in result.stderr
    # The message wraps, so match on a phrase that cannot straddle a break.
    assert "a bug in the CLI" in result.stderr


def test_an_unrelated_write_is_waved_through():
    result = run(DENY, write_of("/project/report.md"))
    assert result.returncode == 0
    assert result.stderr == ""


def test_a_similarly_named_file_is_not_a_record():
    """The match is on the exact filename, so a note about availability is
    not mistaken for the record itself."""
    for path in (
        "/x/availability.json.bak",
        "/x/my-availability.json",
        "/x/availability.md",
    ):
        assert run(DENY, write_of(path)).returncode == 0


@pytest.mark.parametrize(
    "payload",
    ["", "not json at all", "{}", '{"tool_input": {}}', '{"tool_input": null}'],
)
def test_malformed_hook_input_does_not_block_the_session(payload):
    """A hook that crashes on an unexpected payload blocks every write in the
    session, which is far worse than missing one check."""
    assert run(DENY, payload).returncode == 0


def test_an_edit_carrying_a_path_under_another_key():
    """Different tools name the path differently; the hook reads both."""
    assert run(DENY, {"tool_input": {"path": "/x/availability.json"}}).returncode == 2


def bash_command(command: str) -> dict:
    return {"tool_name": "Bash", "tool_input": {"command": command}}


@pytest.mark.parametrize(
    "command",
    [
        "echo '{}' > papers/10.1038_x/availability.json",
        "echo '{}' >> availability.json",
        "echo '{}' >availability.json",
        "jq .ids a.json > store/x/availability.json",
        "cat edited.json | tee /store/x/availability.json",
        "sed -i '' 's/a/b/' store/x/availability.json",
        "sed -i.bak s/a/b/ availability.json",
        "cp edited.json store/x/availability.json",
        "mv /tmp/new.json availability.json",
        "dd if=edited.json of=availability.json",
        "cd store/x && echo '{}' > availability.json",
        "echo hi && sudo tee availability.json",
    ],
)
def test_a_shell_write_to_a_record_is_denied(command):
    """The file tools were covered; `echo ... > availability.json` was not."""
    result = run(DENY, bash_command(command))
    assert result.returncode == 2, command
    assert "paper-access note" in result.stderr


@pytest.mark.parametrize(
    "command",
    [
        "cat store/x/availability.json",
        "jq .route store/x/availability.json > route.txt",
        "paper-access show --store store --id 10.1038/x",
        "cp store/x/availability.json backup.json",
        "grep -n doi availability.json",
        "sed 's/a/b/' availability.json",
        "echo availability.json > list.txt",
        "ls store/x/availability.json",
        "echo 'a > availability.json'",
        "tee notes.txt",
        "paper-access fetch --store store --id 10.1038/x",
    ],
)
def test_reading_or_naming_a_record_in_a_shell_command_is_allowed(command):
    result = run(DENY, bash_command(command))
    assert result.returncode == 0, command
    assert result.stderr == ""


@pytest.fixture
def tree(tmp_path):
    """A working directory with a store, a tree that holds a record, and one that does not."""
    (tmp_path / "edited").mkdir()
    (tmp_path / "edited" / "availability.json").write_text("{}")
    (tmp_path / "store" / "x").mkdir(parents=True)
    (tmp_path / "store" / "x" / "availability.json").write_text("{}")
    (tmp_path / "other").mkdir()
    (tmp_path / "other" / "notes.txt").write_text("n")
    (tmp_path / "file1.txt").write_text("a")
    return tmp_path


def bash_in(cwd, command):
    return {"tool_name": "Bash", "cwd": str(cwd), "tool_input": {"command": command}}


@pytest.mark.parametrize(
    "command",
    [
        # a directory destination: what is copied in may be a record
        "cp -r edited/ store/x/",
        "cp -r edited store/x",
        "cp -a edited/. store/x/",
        "rsync -a edited/ store/x/",
        "mv edited store/x",
        "cp -r ed* store/x/",
        "cp availability.json store/x/",
        # find and xargs wrapping a writer
        "find . -name x.json -exec cp {} availability.json \\;",
        "find . -name x.json -execdir cp {} availability.json +",
        "echo x.json | xargs -I{} cp {} availability.json",
        "find . -fprint availability.json",
        # -t DIR, with the record in either position
        "cp -t store/x availability.json file1.txt",
        "cp -t store/x file1.txt availability.json",
        "install -t store/x availability.json",
        # a shell, a prefix
        "bash -c 'echo {} > availability.json'",
        "sh -c \"cp a availability.json\"",
        "nice cp a availability.json",
    ],
)
def test_the_shell_idioms_the_review_found_are_denied(tree, command):
    result = run(DENY, bash_in(tree, command))
    assert result.returncode == 2, command


@pytest.mark.parametrize(
    "command",
    [
        "cp -t store/x file1.txt",
        "cp -r other/ store/x/",
        "cp file1.txt store/x/",
        "cp store/x/availability.json backup.json",
        "cp store/x/availability.json other/backup.json",
        "rsync -a other/ store/x/",
        "find . -name x.json -exec ls {} \\;",
        "find . -name '*.json' -print",
        "echo x | xargs echo availability.json",
        "xargs -n1 cat",
        "bash -c 'cat availability.json'",
    ],
)
def test_copies_and_wrappers_that_write_no_record_are_allowed(tree, command):
    result = run(DENY, bash_in(tree, command))
    assert result.returncode == 0, command


def test_a_copy_into_a_directory_without_a_cwd_is_judged_on_the_names_alone():
    """No cwd, no looking inside: a source named as the record is still caught."""
    assert run(DENY, bash_command("cp -t store/x availability.json file1.txt")).returncode == 2
    assert run(DENY, bash_command("cp -r edited/ store/x/")).returncode == 0


def test_a_shell_command_the_hook_cannot_parse_is_allowed():
    """Fail open: an unbalanced quote must not block every Bash call."""
    assert run(DENY, bash_command("echo 'unterminated > availability.json")).returncode == 0


def test_the_record_write_ban_is_wired_to_bash_too():
    manifest = json.loads((HOOKS / "hooks.json").read_text())
    (entry,) = [e for e in manifest["hooks"]["PreToolUse"] if "deny_record_write" in json.dumps(e)]
    assert "Bash" in entry["matcher"].split("|")


# -- the citation check -------------------------------------------------


def test_the_refs_check_is_off_unless_a_store_is_named():
    """Self-scoping: without PAPER_ACCESS_STORE it must not fire on every
    markdown file in the session, and must not pay a uvx cold start to find
    that out."""
    result = run(CHECK_REFS, write_of("/project/report.md"))
    assert result.returncode == 0
    assert result.stderr == ""


def test_the_refs_check_ignores_the_records_themselves(tmp_path):
    record = tmp_path / "availability.json"
    record.write_text("{}")
    result = run(
        CHECK_REFS,
        write_of(str(record)),
        env={"PAPER_ACCESS_STORE": str(tmp_path)},
    )
    assert result.returncode == 0


def test_the_refs_check_ignores_a_file_it_cannot_read(tmp_path):
    result = run(
        CHECK_REFS,
        write_of(str(tmp_path / "gone.md")),
        env={"PAPER_ACCESS_STORE": str(tmp_path)},
    )
    assert result.returncode == 0


def test_a_checker_that_cannot_run_says_so_rather_than_passing_quietly(tmp_path):
    """uvx absent must read as 'unchecked', never as 'checked and fine'."""
    doc = tmp_path / "report.md"
    doc.write_text("see 10.1038/s41586-023-06812-z")
    result = run(
        CHECK_REFS,
        write_of(str(doc)),
        env={"PAPER_ACCESS_STORE": str(tmp_path), "PATH": "/nonexistent"},
    )
    assert result.returncode == 0
    assert "unchecked" in result.stderr


# -- the manifest the harness reads ------------------------------------


def test_the_hooks_manifest_wires_both_scripts_to_the_right_events():
    manifest = json.loads((HOOKS / "hooks.json").read_text())
    events = manifest["hooks"]

    pre = json.dumps(events["PreToolUse"])
    assert "deny_record_write.py" in pre
    # The ban has to land before the write, not after it: a record validated
    # afterwards has already been overwritten.
    assert "Write" in events["PreToolUse"][0]["matcher"]

    post = json.dumps(events["PostToolUse"])
    assert "check_refs.py" in post
    assert "check_supplements.py" in post
    assert "deny_record_write.py" not in post


def test_every_command_in_the_manifest_points_at_a_script_that_exists():
    manifest = json.loads((HOOKS / "hooks.json").read_text())
    for entries in manifest["hooks"].values():
        for entry in entries:
            for hook in entry["hooks"]:
                command = hook["command"]
                assert "${CLAUDE_PLUGIN_ROOT}" in command
                name = command.rsplit("/", 1)[-1].rstrip('"')
                assert (HOOKS / name).is_file(), name


def test_a_record_carrying_supplements_is_denied_just_the_same():
    """The supplements block lives inside availability.json, so retrieval is
    protected by the ban already shipped — but only if the match is on the
    filename rather than on anything about the contents."""
    result = run(DENY, write_of("/x/10.1038_y/availability.json"))
    assert result.returncode == 2


# -- author-annotation-columns: the picks check ------------------------

PICKS_HOOKS = HOOKS.parent.parent / "author-annotation-columns" / "hooks"
CHECK_PICKS = PICKS_HOOKS / "check_picks.py"

# The installed checker, so the hook is exercised end to end without uvx or
# the network. CI installs obs-column-eval into the same environment.
LOCAL_CHECKER = Path(sys.executable).parent / "obs-column-eval"
needs_checker = pytest.mark.skipif(not LOCAL_CHECKER.exists(),
                                   reason="obs-column-eval is not installed here")


def picks_report(tmp_path: Path, cell_type: list[str]) -> Path:
    """A report beside a TSV obs: TSV so these tests need no pyarrow."""
    (tmp_path / "obs.tsv").write_text("\tauthor_cell_type\tOrgan\nc1\tT\tlung\n")
    path = tmp_path / "picks.json"
    path.write_text(json.dumps({
        "schema_version": 1, "source": "obs.tsv", "requested": ["cell_type"],
        "picks": {"cell_type": cell_type},
        "reasoning": {"author-celltype-picker": "author labels"},
    }))
    return path


def run_picks(path: Path, **env: str):
    return run(CHECK_PICKS, write_of(str(path)),
               env={"OBS_COLUMN_EVAL_BIN": str(LOCAL_CHECKER), **env})


@needs_checker
def test_a_report_naming_real_columns_passes(tmp_path):
    result = run_picks(picks_report(tmp_path, ["author_cell_type"]))
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""


@needs_checker
def test_a_report_naming_an_invented_column_is_flagged(tmp_path):
    result = run_picks(picks_report(tmp_path, ["author_cell_type", "celltype.l3"]))
    assert result.returncode == 2
    assert "`celltype.l3` is not a column" in result.stderr
    # Not just a refusal: what to do about it.
    assert "copy each column name exactly" in result.stderr


@needs_checker
def test_a_recased_column_is_flagged_with_the_real_name(tmp_path):
    result = run_picks(picks_report(tmp_path, ["Author_Cell_Type"]))
    assert result.returncode == 2
    assert "did you mean `author_cell_type`" in result.stderr


@needs_checker
def test_a_report_that_is_not_json_is_flagged(tmp_path):
    path = tmp_path / "picks.json"
    path.write_text("{\"picks\": ")
    assert run_picks(path).returncode == 2


def test_only_a_file_named_picks_json_is_checked(tmp_path):
    other = tmp_path / "report.json"
    other.write_text(json.dumps({"picks": {"cell_type": ["nope"]}}))
    result = run(CHECK_PICKS, write_of(str(other)),
                 env={"OBS_COLUMN_EVAL_BIN": "/nonexistent"})
    assert result.returncode == 0
    assert result.stderr == ""


def test_a_scoring_picks_file_is_not_mistaken_for_a_report(tmp_path):
    """`obs-column-eval score` reads `{dataset_id: ...}` files that are also
    called picks.json. They have none of a report's keys."""
    path = tmp_path / "picks.json"
    path.write_text(json.dumps({"0054013c": {"picks": ["x"], "reasoning": "y"}}))
    result = run(CHECK_PICKS, write_of(str(path)),
                 env={"OBS_COLUMN_EVAL_BIN": "/nonexistent"})
    assert result.returncode == 0
    assert result.stderr == ""


def test_a_picks_checker_that_cannot_run_says_so(tmp_path):
    """A missing checker must read as 'unchecked', never as 'checked and fine',
    and must not block the session."""
    result = run_picks(picks_report(tmp_path, ["nope"]),
                       OBS_COLUMN_EVAL_BIN="/nonexistent/obs-column-eval")
    assert result.returncode == 0
    assert "unchecked" in result.stderr


@pytest.mark.parametrize(
    "payload",
    ["", "not json at all", "[]", "{}", '{"tool_input": {}}', '{"tool_input": null}'],
)
def test_malformed_input_does_not_block_a_picks_write(payload):
    assert run(CHECK_PICKS, payload).returncode == 0


def test_the_picks_manifest_runs_after_the_write():
    """PostToolUse: the check reads the file, so it has to be on disk."""
    manifest = json.loads((PICKS_HOOKS / "hooks.json").read_text())
    events = manifest["hooks"]
    assert set(events) == {"PostToolUse"}
    (entry,) = events["PostToolUse"]
    assert "Write" in entry["matcher"] and "Edit" in entry["matcher"]
    (hook,) = entry["hooks"]
    assert hook["command"].endswith('/hooks/check_picks.py"')
    assert "${CLAUDE_PLUGIN_ROOT}" in hook["command"]
    assert CHECK_PICKS.is_file()



# -- paper-access: the supplement manifest check -----------------------

PAPER_ACCESS_BIN = (HOOKS.parent.parent.parent / "packages" / "paper-access"
                    / ".venv" / "bin" / "paper-access")
needs_paper_access = pytest.mark.skipif(
    not PAPER_ACCESS_BIN.exists(), reason="paper-access is not installed here (run ./dev.sh)")

DOI = "10.1038/x1"
BODY = b"gene,logfc\nA,1.5\n"


def supp_store(tmp_path: Path, doi: str = DOI, **tweak) -> Path:
    """A one-paper store whose availability.json is written directly."""
    import hashlib

    pdir = tmp_path / "store" / doi.replace("/", "_")
    (pdir / "supplements" / "files").mkdir(parents=True)
    (pdir / "supplements" / "files" / "t1.csv").write_bytes(BODY)
    entry = {
        "file_id": "t1.csv", "status": "present", "media_type": "csv",
        "path": "supplements/files/t1.csv", "size_bytes": len(BODY),
        "sha256": hashlib.sha256(BODY).hexdigest(),
        "retrieval": {"route": "europepmc_bundle"},
    }
    entry.update(tweak)
    (pdir / "availability.json").write_text(json.dumps({
        "schema_version": 1, "input": doi, "ids": {"doi": {"value": doi, "from": "input"}},
        "route": "europepmc",
        "local_source": {"kind": "jats", "path": "source/paper.jats.xml",
                         "sha256": "a" * 64, "bytes": 42},
        "metadata": {"source_api": "europepmc", "retrieved_at": "2026-01-01T00:00:00+00:00",
                     "title": "An atlas"},
        "attempts": [{"route": "europepmc", "outcome": "ok"}],
        "fetched_at": "2026-01-01T00:00:00+00:00",
        "supplements": {"files": [entry]},
    }))
    return tmp_path / "store"


def bash_of(command: str, **extra) -> dict:
    return {"tool_name": "Bash", "tool_input": {"command": command}, **extra}


def run_supp(payload, **env: str):
    return run(CHECK_SUPP, payload, env={"PAPER_ACCESS_BIN": str(PAPER_ACCESS_BIN), **env})


def test_a_command_that_is_not_a_supplements_command_is_ignored(tmp_path):
    store = supp_store(tmp_path)
    for command in (
        f"ls {store}",
        f"paper-access fetch --store {store} --id {DOI}",
        f"paper-access supplements show --store {store} --id {DOI}",
        f"paper-access supplements list --store {store} --all",
        f"paper-access supplements check --store {store} --all",
    ):
        result = run_supp(bash_of(command), PAPER_ACCESS_BIN="/nonexistent")
        assert result.returncode == 0 and result.stderr == "", command


@needs_paper_access
def test_a_clean_store_passes(tmp_path):
    store = supp_store(tmp_path)
    result = run_supp(bash_of(f"paper-access supplements fetch --store {store} --id {DOI}"))
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""


@needs_paper_access
def test_a_deleted_file_is_flagged_and_the_message_says_what_to_do(tmp_path):
    store = supp_store(tmp_path)
    (store / "10.1038_x1" / "supplements" / "files" / "t1.csv").unlink()
    result = run_supp(bash_of(f"paper-access supplements unpack --store {store} --id {DOI}"))
    assert result.returncode == 2
    assert DOI in result.stderr and "t1.csv" in result.stderr and "not on disk" in result.stderr
    assert "--retry" in result.stderr
    assert "Never edit availability.json" in result.stderr


@needs_paper_access
def test_a_wrong_digest_is_flagged(tmp_path):
    store = supp_store(tmp_path, sha256="b" * 64)
    result = run_supp(bash_of(f"paper-access supplements adopt --store {store} --id {DOI} "
                              "--incoming /somewhere"))
    assert result.returncode == 2
    assert "sha256" in result.stderr


@needs_paper_access
def test_a_path_escaping_the_store_is_flagged(tmp_path):
    (tmp_path / "store").mkdir()
    (tmp_path / "outside.csv").write_bytes(BODY)
    store = supp_store(tmp_path, path="../../outside.csv")
    result = run_supp(bash_of(f"paper-access supplements fetch --store {store} --id {DOI}"))
    assert result.returncode == 2
    assert "not inside the paper directory" in result.stderr


@needs_paper_access
def test_all_is_handled_and_every_failing_paper_is_named(tmp_path):
    store = supp_store(tmp_path)
    (store / "10.1038_x1" / "supplements" / "files" / "t1.csv").unlink()
    result = run_supp(bash_of(f"paper-access supplements fetch --store {store} --all --retry"))
    assert result.returncode == 2
    assert DOI in result.stderr


@needs_paper_access
def test_all_is_a_quick_check_and_says_digests_were_not_read(tmp_path):
    """#46: --all would hash every file in the store and can run out of the
    hook's time. It checks existence and size, and says what it skipped."""
    store = supp_store(tmp_path, sha256="b" * 64)  # wrong digest, right size
    result = run_supp(bash_of(f"paper-access supplements fetch --store {store} --all"))
    assert result.returncode == 0
    assert "sha256 was not verified" in result.stderr
    assert "supplements check" in result.stderr


@needs_paper_access
def test_all_still_catches_a_missing_file_and_names_the_skipped_digests(tmp_path):
    store = supp_store(tmp_path)
    (store / "10.1038_x1" / "supplements" / "files" / "t1.csv").unlink()
    result = run_supp(bash_of(f"paper-access supplements fetch --store {store} --all"))
    assert result.returncode == 2
    assert "not on disk" in result.stderr
    assert "sha256 was not verified" in result.stderr


@needs_paper_access
def test_a_named_paper_is_still_checked_with_its_digest(tmp_path):
    store = supp_store(tmp_path, sha256="b" * 64)
    result = run_supp(bash_of(f"paper-access supplements fetch --store {store} --id {DOI}"))
    assert result.returncode == 2
    assert "sha256 does not match" in result.stderr
    assert "was not verified" not in result.stderr


@needs_paper_access
def test_an_alias_a_uvx_prefix_and_a_chain_are_all_recognised(tmp_path):
    store = supp_store(tmp_path, sha256="b" * 64)
    for command in (
        f"uvx --from 'https://x/y.tar.gz#subdirectory=packages/paper-access' paper-access "
        f"supplements fetch --store={store} --id={DOI}",
        f"cd /tmp && paper-access supplements fetch --id {DOI} --store '{store}' | tail",
    ):
        assert run_supp(bash_of(command)).returncode == 2, command


@needs_paper_access
def test_a_relative_store_resolves_against_the_hook_cwd(tmp_path):
    supp_store(tmp_path, sha256="b" * 64)
    result = run_supp(bash_of(f"paper-access supplements fetch --store store --id {DOI}",
                              cwd=str(tmp_path)))
    assert result.returncode == 2


def test_a_command_with_no_store_or_selection_is_left_alone():
    for command in ("paper-access supplements fetch --id x",
                    "paper-access supplements fetch --store /s",
                    "paper-access supplements fetch --store 'unterminated"):
        result = run_supp(bash_of(command), PAPER_ACCESS_BIN="/nonexistent")
        assert result.returncode == 0 and result.stderr == "", command


@pytest.mark.parametrize(
    "payload",
    ["", "not json at all", "[]", "{}", '{"tool_input": {}}', '{"tool_input": null}',
     '{"tool_input": {"command": 7}}', '{"tool_input": "x"}'],
)
def test_malformed_input_does_not_block_a_supplements_command(payload):
    assert run_supp(payload).returncode == 0


def test_a_supplements_checker_that_cannot_run_says_so(tmp_path):
    store = supp_store(tmp_path)
    result = run_supp(bash_of(f"paper-access supplements fetch --store {store} --id {DOI}"),
                      PAPER_ACCESS_BIN="/nonexistent/paper-access")
    assert result.returncode == 0
    assert "unchecked" in result.stderr


def test_the_supplements_hook_runs_after_bash():
    manifest = json.loads((HOOKS / "hooks.json").read_text())
    (entry,) = [e for e in manifest["hooks"]["PostToolUse"]
                if "check_supplements.py" in json.dumps(e)]
    assert entry["matcher"] == "Bash"
    (hook,) = entry["hooks"]
    assert hook["command"].endswith('/hooks/check_supplements.py"')
    assert hook["timeout"] >= 120
    assert "supplement" in manifest["description"]
    assert CHECK_SUPP.is_file()


def test_a_paper_that_was_never_fetched_is_unchecked_not_flagged(tmp_path):
    """The command already said 'fetch the paper first'; the hook must not add
    a misleading 'retry' on top."""
    bin_ = Path(__file__).resolve().parents[1] / "packages/paper-access/.venv/bin/paper-access"
    if not bin_.exists():
        pytest.skip("paper-access venv not built; run ./dev.sh")
    script = Path(__file__).resolve().parents[1] / "plugins/paper-access/hooks/check_supplements.py"
    payload = {"tool_input": {"command":
               f"paper-access supplements fetch --store {tmp_path} --id PMC1"}}
    proc = subprocess.run(
        [sys.executable, str(script)], input=json.dumps(payload), capture_output=True,
        text=True, env={**os.environ, "PAPER_ACCESS_BIN": str(bin_)},
    )
    assert proc.returncode == 0
    assert "unchecked" in proc.stderr


# -- gene-identity: the gene records check ------------------------------

GENE_HOOKS = HOOKS.parent.parent / "gene-identity" / "hooks"
CHECK_GENES = GENE_HOOKS / "check_gene_records.py"

GENE_ID_BIN = Path(sys.executable).parent / "gene-id"
needs_gene_id = pytest.mark.skipif(not GENE_ID_BIN.exists(),
                                   reason="gene-identity is not installed here")

DRD1 = {"name": "D1", "taxon": "NCBITaxon:10090", "outcome": "GENE",
        "ncbi_gene_id": "NCBIGene:13488", "symbol": "Drd1", "gene_taxon": "NCBITaxon:10090",
        "method": "PAPER_DEFINITION", "rationale": "dopamine D1 receptor"}


def gene_cache(tmp_path: Path, resolved=("NCBIGene:13488",)) -> Path:
    """What earlier lookups would have left: Drd1 known, and in the resolve log."""
    d = tmp_path / "cache"
    d.mkdir()
    (d / "genes.json").write_text(json.dumps(
        {"NCBIGene:13488": {"label": "Drd1", "taxon": "NCBITaxon:10090"}}))
    (d / "resolved.json").write_text(json.dumps({i: {"name": "D1"} for i in resolved}))
    return d


def run_genes(payload, cache: Path, **env: str):
    # Nothing here may reach the network: an uncached lookup hits a closed port.
    return run(CHECK_GENES, payload, env={
        "GENE_ID_BIN": str(GENE_ID_BIN), "GENE_IDENTITY_CACHE": str(cache),
        "GENE_IDENTITY_NODENORM_URL": "http://127.0.0.1:9",
        "GENE_IDENTITY_EUTILS_URL": "http://127.0.0.1:9", **env})


def records_file(tmp_path: Path, records: list[dict], name="out.gene-records.json") -> Path:
    path = tmp_path / name
    path.write_text(json.dumps(records))
    return path


@needs_gene_id
def test_a_correct_record_passes(tmp_path):
    result = run_genes(write_of(str(records_file(tmp_path, [DRD1]))), gene_cache(tmp_path))
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""


@needs_gene_id
def test_a_source_wording_symbol_is_flagged_with_the_official_one(tmp_path):
    rec = {**DRD1, "symbol": "D1"}
    result = run_genes(write_of(str(records_file(tmp_path, [rec]))), gene_cache(tmp_path))
    assert result.returncode == 2
    assert "is 'Drd1'" in result.stderr
    assert "from `gene-id resolve`" in result.stderr   # what to do, not just a refusal


@needs_gene_id
def test_an_id_the_lookup_never_returned_is_flagged(tmp_path):
    result = run_genes(write_of(str(records_file(tmp_path, [DRD1]))),
                       gene_cache(tmp_path, resolved=()))
    assert result.returncode == 2
    assert "never returned by `gene-id resolve`" in result.stderr


@needs_gene_id
def test_a_schema_violation_is_flagged(tmp_path):
    rec = {**DRD1, "kind": "GENE_FAMILY"}
    result = run_genes(write_of(str(records_file(tmp_path, [rec]))), gene_cache(tmp_path))
    assert result.returncode == 2 and "[0] (D1).kind" in result.stderr


@needs_gene_id
def test_an_uncached_gene_offline_is_unchecked_not_flagged(tmp_path):
    rec = {**DRD1, "ncbi_gene_id": "NCBIGene:20604", "symbol": "Sst"}
    result = run_genes(write_of(str(records_file(tmp_path, [rec]))),
                       gene_cache(tmp_path, resolved=("NCBIGene:20604",)))
    assert result.returncode == 0
    assert "UNCHECKED NCBIGene:20604" in result.stderr


@needs_gene_id
def test_a_relative_records_path_resolves_against_the_hook_cwd(tmp_path):
    records_file(tmp_path, [{**DRD1, "symbol": "D1"}])
    payload = {**write_of("out.gene-records.json"), "cwd": str(tmp_path)}
    assert run_genes(payload, gene_cache(tmp_path)).returncode == 2


@needs_gene_id
def test_a_records_file_that_is_not_json_is_sent_back(tmp_path):
    path = tmp_path / "out.gene-records.json"
    path.write_text('[{"name":"PV","outcome":"GENE",')
    result = run_genes(write_of(str(path)), gene_cache(tmp_path))
    assert result.returncode == 2 and "not valid JSON" in result.stderr


@needs_gene_id
def test_a_bash_write_of_a_records_file_is_checked(tmp_path):
    path = records_file(tmp_path, [{**DRD1, "symbol": "D1"}])
    payload = {"tool_name": "Bash", "cwd": str(tmp_path), "tool_input": {
        "command": f"cat > {path.name} <<'EOF'\n[]\nEOF"}}
    assert run_genes(payload, gene_cache(tmp_path)).returncode == 2


def test_a_bash_command_naming_no_records_file_is_ignored(tmp_path):
    payload = {"tool_input": {"command": "ls -la && echo records.json"}}
    result = run(CHECK_GENES, payload, env={
        "GENE_ID_BIN": "/nonexistent", "GENE_IDENTITY_CACHE": str(tmp_path / "state")})
    assert result.returncode == 0 and result.stderr == "" and result.stdout == ""


@needs_gene_id
def test_unchecked_reaches_the_model_as_additional_context(tmp_path):
    rec = {**DRD1, "ncbi_gene_id": "NCBIGene:20604", "symbol": "Sst"}
    result = run_genes(write_of(str(records_file(tmp_path, [rec]))),
                       gene_cache(tmp_path, resolved=("NCBIGene:20604",)))
    out = json.loads(result.stdout)["hookSpecificOutput"]
    assert out["hookEventName"] == "PostToolUse" and "UNCHECKED NCBIGene:20604" in out["additionalContext"]


def test_only_a_gene_records_file_is_checked(tmp_path):
    other = records_file(tmp_path, [{"nonsense": True}], name="records.json")
    result = run(CHECK_GENES, write_of(str(other)), env={
        "GENE_ID_BIN": "/nonexistent", "GENE_IDENTITY_CACHE": str(tmp_path / "state")})
    assert result.returncode == 0
    assert result.stderr == ""


def test_a_gene_checker_that_cannot_run_says_so(tmp_path):
    path = records_file(tmp_path, [DRD1])
    result = run(CHECK_GENES, write_of(str(path)),
                 env={"GENE_ID_BIN": "/nonexistent/gene-id",
                      "GENE_IDENTITY_CACHE": str(tmp_path / "state")})
    assert result.returncode == 0
    assert "unchecked" in result.stderr


@pytest.mark.parametrize(
    "payload",
    ["", "not json at all", "[]", "{}", '{"tool_input": {}}', '{"tool_input": null}',
     '{"tool_input": {"file_path": 3}}'],
)
def test_malformed_input_does_not_block_a_gene_records_write(payload):
    assert run(CHECK_GENES, payload).returncode == 0


def test_the_gene_records_manifest_runs_after_the_write():
    """PostToolUse: the check reads the file, so it has to be on disk."""
    manifest = json.loads((GENE_HOOKS / "hooks.json").read_text())
    events = manifest["hooks"]
    assert set(events) == {"PostToolUse"}
    (entry,) = events["PostToolUse"]
    assert "Write" in entry["matcher"] and "Edit" in entry["matcher"]
    assert "Bash" in entry["matcher"]
    (hook,) = entry["hooks"]
    assert hook["command"].endswith('/hooks/check_gene_records.py"')
    assert "${CLAUDE_PLUGIN_ROOT}" in hook["command"]
    assert CHECK_GENES.is_file()


# -- a checker failure is not a failing record, and shell-built names (issue #95)

def fake_gene_id(tmp_path: Path, code: int, stderr: str = "", verdict: bool = False) -> Path:
    """A stand-in for ``gene-id``: logs the path it is given, then exits ``code``.

    ``verdict`` prints ``gene-id check``'s own header for that path before ``stderr``.
    """
    script = tmp_path / "fake-gene-id"
    header = ("printf '%s: 1 problem(s)\\n  [0] (D1).symbol is 'Drd1'\\n' \"$2\" >&2\n"
              if verdict else "")
    script.write_text("#!/bin/sh\n"
                      f"echo \"$2\" >> {tmp_path / 'checked.log'}\n"
                      f"{header}"
                      f"printf '%s' {json.dumps(stderr)} >&2\n"
                      f"exit {code}\n")
    script.chmod(0o755)
    return script


def run_fake_genes(tmp_path: Path, payload, code=2, stderr="", verdict=True):
    fake = fake_gene_id(tmp_path, code, stderr, verdict)
    return run(CHECK_GENES, payload, env={
        "GENE_ID_BIN": str(fake), "GENE_IDENTITY_CACHE": str(tmp_path / "state")})


def gene_bash_at(cwd: Path, command: str) -> dict:
    return {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(cwd)}


def gene_checked(tmp_path: Path) -> list[str]:
    log = tmp_path / "checked.log"
    return log.read_text().split() if log.exists() else []


@pytest.mark.parametrize("stderr", [
    # argparse on an install without `check`
    "usage: gene-id [-h] ...\ngene-id: error: argument cmd: invalid choice: 'check'",
    # uvx unable to fetch the pinned archive (offline, tag not yet published)
    "error: Failed to download distribution",
])
def test_a_gene_exit_2_that_is_not_the_checkers_verdict_fails_open(tmp_path, stderr):
    path = records_file(tmp_path, [DRD1])
    result = run_fake_genes(tmp_path, write_of(str(path)), stderr=stderr, verdict=False)
    assert result.returncode == 0
    assert "unchecked" in result.stderr
    assert "additionalContext" in result.stdout
    assert "Do not report a record" not in result.stderr


def test_a_gene_exit_2_with_the_checkers_verdict_is_flagged(tmp_path):
    path = records_file(tmp_path, [DRD1])
    result = run_fake_genes(tmp_path, write_of(str(path)))
    assert result.returncode == 2
    assert "(D1).symbol" in result.stderr
    assert "from `gene-id resolve`" in result.stderr


def test_a_verdict_header_for_another_file_is_not_a_verdict(tmp_path):
    path = records_file(tmp_path, [DRD1])
    result = run_fake_genes(tmp_path, write_of(str(path)), verdict=False,
                            stderr="/elsewhere/x.gene-records.json: 1 problem(s)\n")
    assert result.returncode == 0 and "unchecked" in result.stderr


GENE_VAR_WRITE = 'SYMBOL=Drd1\nOUT="${SYMBOL}.gene-records.json"\ncat > "$OUT" <<EOF\n[]\nEOF'


@pytest.mark.parametrize("where", [".", "out"])
def test_a_gene_record_named_through_a_shell_variable_is_still_checked(tmp_path, where):
    work = tmp_path / "work"
    (work / where).mkdir(parents=True, exist_ok=True)
    rec = records_file(work / where, [DRD1], name="Drd1.gene-records.json")
    result = run_fake_genes(tmp_path, gene_bash_at(work, GENE_VAR_WRITE))
    assert result.returncode == 2 and "(D1).symbol" in result.stderr
    assert gene_checked(tmp_path) == [str(rec.resolve())]


def test_an_unchanged_gene_record_is_not_rechecked_after_every_command(tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    rec = records_file(work, [DRD1], name="Drd1.gene-records.json")
    assert run_fake_genes(tmp_path, gene_bash_at(work, GENE_VAR_WRITE)).returncode == 2
    assert run_fake_genes(tmp_path, gene_bash_at(work, "ls")).returncode == 0
    assert len(gene_checked(tmp_path)) == 1
    rec.write_text(json.dumps([{**DRD1, "rationale": "changed"}]))
    os.utime(rec, ns=(rec.stat().st_atime_ns, rec.stat().st_mtime_ns + 10**9))
    assert run_fake_genes(tmp_path, gene_bash_at(work, "ls")).returncode == 2
    assert len(gene_checked(tmp_path)) == 2


def test_an_old_gene_record_is_not_swept_up_by_an_unrelated_command(tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    rec = records_file(work, [DRD1], name="Drd1.gene-records.json")
    old = rec.stat().st_mtime - 3600
    os.utime(rec, (old, old))
    assert run_fake_genes(tmp_path, gene_bash_at(work, "ls")).returncode == 0
    assert gene_checked(tmp_path) == []


def test_a_gene_check_that_could_not_run_is_retried(tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    records_file(work, [DRD1], name="Drd1.gene-records.json")
    first = run_fake_genes(tmp_path, gene_bash_at(work, GENE_VAR_WRITE), code=1, verdict=False)
    assert first.returncode == 0
    assert run_fake_genes(tmp_path, gene_bash_at(work, "ls")).returncode == 2
    assert len(gene_checked(tmp_path)) == 2


def test_a_built_gene_records_name_that_turns_up_nowhere_is_reported_unchecked(tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    result = run_fake_genes(tmp_path, gene_bash_at(work, GENE_VAR_WRITE))
    assert result.returncode == 0
    assert "cannot resolve" in result.stderr and "additionalContext" in result.stdout
    assert gene_checked(tmp_path) == []


def test_hidden_directories_are_not_scanned_for_gene_records(tmp_path):
    work = tmp_path / "work"
    (work / ".venv").mkdir(parents=True)
    records_file(work / ".venv", [DRD1], name="Drd1.gene-records.json")
    assert run_fake_genes(tmp_path, gene_bash_at(work, "ls")).returncode == 0
    assert gene_checked(tmp_path) == []


# -- dataset-retrieval: the retrieval record check ----------------------

RETRIEVAL_HOOKS = HOOKS.parent.parent / "dataset-retrieval" / "hooks"
CHECK_RETRIEVAL = RETRIEVAL_HOOKS / "check_retrieval.py"

DATASET_RETRIEVAL_BIN = Path(sys.executable).parent / "dataset-retrieval"
needs_dataset_retrieval = pytest.mark.skipif(
    not DATASET_RETRIEVAL_BIN.exists(), reason="dataset-retrieval is not installed here")

GSE_URL = ("https://ftp.ncbi.nlm.nih.gov/geo/series/GSE124nnn/GSE124847/suppl/"
           "GSE124847_OLM_gene_counts.tsv.gz")
RETRIEVAL = {
    "schema_version": "1", "accession": "GSE124847", "portal": "geo", "landing_url": None,
    "status": "blocked",
    "chosen": [{"name": "GSE124847_OLM_gene_counts.tsv.gz", "url": GSE_URL, "role": "counts",
                "reason": "Raw integer counts."}],
    "rejected": [{"name": "GSE124847_OLM_tpm.tsv.gz", "reason": "TPM."}],
    "blockers": [{"code": "labels_absent", "detail": "No per-cell labels in the deposit."}],
}


def listing_cache(tmp_path: Path, accession="GSE124847") -> Path:
    """What an earlier `list-files` would have logged."""
    d = tmp_path / "cache"
    d.mkdir()
    files = [{"name": "GSE124847_OLM_gene_counts.tsv.gz", "url": GSE_URL, "role_hint": "counts"},
             {"name": "GSE124847_OLM_tpm.tsv.gz", "url": GSE_URL.replace("gene_counts", "tpm"),
              "role_hint": "normalised"}]
    (d / "listings.jsonl").write_text(json.dumps(
        {"logged_at": "2026-12-07T00:00:00+00:00", "accession": accession, "portal": "geo",
         "kind": "dataset", "files": files, "blockers": []}) + "\n")
    return d


def run_retrieval(payload, cache: Path, **env: str):
    return run(CHECK_RETRIEVAL, payload, env={
        "DATASET_RETRIEVAL_BIN": str(DATASET_RETRIEVAL_BIN),
        "DATASET_RETRIEVAL_CACHE": str(cache), **env})


def retrieval_file(tmp_path: Path, record, name="GSE124847.retrieval.json") -> Path:
    path = tmp_path / name
    path.write_text(json.dumps(record))
    return path


@needs_dataset_retrieval
def test_a_correct_retrieval_record_passes(tmp_path):
    result = run_retrieval(write_of(str(retrieval_file(tmp_path, RETRIEVAL))),
                           listing_cache(tmp_path))
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""


@needs_dataset_retrieval
def test_an_invented_file_is_flagged_with_what_to_do(tmp_path):
    rec = {**RETRIEVAL, "chosen": [{**RETRIEVAL["chosen"][0], "name": "GSE124847_counts.csv"}]}
    result = run_retrieval(write_of(str(retrieval_file(tmp_path, rec))), listing_cache(tmp_path))
    assert result.returncode == 2
    assert "unlisted_file: chosen[0].name" in result.stderr
    assert "list-files" in result.stderr        # what to do, not just a refusal


@needs_dataset_retrieval
def test_an_accession_never_listed_is_flagged(tmp_path):
    result = run_retrieval(write_of(str(retrieval_file(tmp_path, RETRIEVAL))),
                           listing_cache(tmp_path, accession="GSE1"))
    assert result.returncode == 2 and "never_listed" in result.stderr


@needs_dataset_retrieval
def test_a_retrieval_schema_violation_is_flagged(tmp_path):
    rec = {**RETRIEVAL, "blockers": []}
    result = run_retrieval(write_of(str(retrieval_file(tmp_path, rec))), listing_cache(tmp_path))
    assert result.returncode == 2 and "schema: blockers" in result.stderr


def test_a_retrieval_file_that_is_not_json_is_flagged(tmp_path):
    path = tmp_path / "GSE1.retrieval.json"
    path.write_text("{nope")
    result = run(CHECK_RETRIEVAL, write_of(str(path)), env={"DATASET_RETRIEVAL_CACHE": str(tmp_path / "state"), "DATASET_RETRIEVAL_BIN": "/nonexistent"})
    assert result.returncode == 2 and "not valid JSON" in result.stderr


@needs_dataset_retrieval
def test_a_bash_named_retrieval_file_is_checked(tmp_path):
    path = retrieval_file(tmp_path, {**RETRIEVAL, "rejected": [{"name": "x", "reason": "r"}]})
    payload = {"tool_name": "Bash", "tool_input": {"command": f"cat > {path} <<'EOF'\n{{}}\nEOF"}}
    result = run_retrieval(payload, listing_cache(tmp_path))
    assert result.returncode == 2 and "unlisted_file: rejected[0].name" in result.stderr


@needs_dataset_retrieval
def test_a_relative_retrieval_path_resolves_against_the_hook_cwd(tmp_path):
    retrieval_file(tmp_path, RETRIEVAL)
    payload = {**write_of("GSE124847.retrieval.json"), "cwd": str(tmp_path)}
    assert run_retrieval(payload, listing_cache(tmp_path, accession="GSE1")).returncode == 2


def test_only_a_retrieval_record_is_checked(tmp_path):
    other = retrieval_file(tmp_path, {"nonsense": True}, name="record.json")
    result = run(CHECK_RETRIEVAL, write_of(str(other)),
                 env={"DATASET_RETRIEVAL_CACHE": str(tmp_path / "state"), "DATASET_RETRIEVAL_BIN": "/nonexistent"})
    assert result.returncode == 0
    assert result.stderr == ""


def test_a_retrieval_checker_that_cannot_run_says_so(tmp_path):
    path = retrieval_file(tmp_path, RETRIEVAL)
    result = run(CHECK_RETRIEVAL, write_of(str(path)),
                 env={"DATASET_RETRIEVAL_CACHE": str(tmp_path / "state"), "DATASET_RETRIEVAL_BIN": "/nonexistent/dataset-retrieval"})
    assert result.returncode == 0
    assert "unchecked" in result.stderr
    assert "additionalContext" in result.stdout     # the model sees it, not only the log


def fake_checker(tmp_path: Path, code: int, stdout: str, stderr: str) -> Path:
    script = tmp_path / "fake-dataset-retrieval"
    script.write_text("#!/bin/sh\n"
                      f"echo \"$2\" >> {tmp_path / 'checked.log'}\n"
                      f"printf '%s' {json.dumps(stdout)}\n"
                      f"printf '%s' {json.dumps(stderr)} >&2\n"
                      f"exit {code}\n")
    script.chmod(0o755)
    return script


@pytest.mark.parametrize("stdout,stderr", [
    # argparse on an install without `check`
    ("", "dataset-retrieval: error: argument command: invalid choice: 'check'"),
    # uvx unable to fetch the pinned archive (offline, tag not yet published)
    ("", "error: Failed to download distribution"),
    # JSON, but not a failing verdict
    ('{"file": "x", "ok": true, "problems": [], "unchecked": []}', ""),
])
def test_an_exit_2_that_is_not_the_checkers_verdict_fails_open(tmp_path, stdout, stderr):
    path = retrieval_file(tmp_path, RETRIEVAL)
    fake = fake_checker(tmp_path, 2, stdout, stderr)
    result = run(CHECK_RETRIEVAL, write_of(str(path)), env={"DATASET_RETRIEVAL_CACHE": str(tmp_path / "state"), "DATASET_RETRIEVAL_BIN": str(fake)})
    assert result.returncode == 0
    assert "unchecked" in result.stderr and "additionalContext" in result.stdout


def test_an_exit_2_with_the_checkers_verdict_is_flagged(tmp_path):
    path = retrieval_file(tmp_path, RETRIEVAL)
    verdict = json.dumps({"file": str(path), "ok": False,
                          "problems": ["unlisted_file: chosen[0].name 'x'"], "unchecked": []})
    fake = fake_checker(tmp_path, 2, verdict, "unlisted_file: chosen[0].name 'x'\n")
    result = run(CHECK_RETRIEVAL, write_of(str(path)), env={"DATASET_RETRIEVAL_CACHE": str(tmp_path / "state"), "DATASET_RETRIEVAL_BIN": str(fake)})
    assert result.returncode == 2
    assert "unlisted_file" in result.stderr


@pytest.mark.parametrize(
    "payload",
    ["", "not json at all", "[]", "{}", '{"tool_input": {}}', '{"tool_input": null}',
     '{"tool_input": {"file_path": 3}}'],
)
def test_malformed_input_does_not_block_a_retrieval_write(payload):
    assert run(CHECK_RETRIEVAL, payload).returncode == 0


def test_the_retrieval_manifest_runs_after_the_write():
    """PostToolUse: the check reads the file, so it has to be on disk."""
    manifest = json.loads((RETRIEVAL_HOOKS / "hooks.json").read_text())
    events = manifest["hooks"]
    assert set(events) == {"PostToolUse"}
    (entry,) = events["PostToolUse"]
    assert "Write" in entry["matcher"] and "Edit" in entry["matcher"]
    assert "Bash" in entry["matcher"]
    (hook,) = entry["hooks"]
    assert hook["command"].endswith('/hooks/check_retrieval.py"')
    assert "${CLAUDE_PLUGIN_ROOT}" in hook["command"]
    assert CHECK_RETRIEVAL.is_file()


# -- records a Bash command writes under a name built in the shell (found in review)

FAILING = json.dumps({"file": "x", "ok": False, "problems": ["unlisted_file: x"],
                      "unchecked": []})


def bash_at(cwd: Path, command: str) -> dict:
    return {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(cwd)}


def run_fake(tmp_path: Path, payload, code=2, stdout=FAILING):
    fake = fake_checker(tmp_path, code, stdout, "unlisted_file: x\n")
    return run(CHECK_RETRIEVAL, payload, env={
        "DATASET_RETRIEVAL_BIN": str(fake), "DATASET_RETRIEVAL_CACHE": str(tmp_path / "state")})


def checked(tmp_path: Path) -> list[str]:
    log = tmp_path / "checked.log"
    return log.read_text().split() if log.exists() else []


VAR_WRITE = 'ACC=GSE999999\nOUT="${ACC}.retrieval.json"\ncat > "$OUT" <<EOF\n{}\nEOF'


@pytest.mark.parametrize("where", [".", "out"])
def test_a_record_named_through_a_shell_variable_is_still_checked(tmp_path, where):
    work = tmp_path / "work"
    (work / where).mkdir(parents=True, exist_ok=True)
    rec = retrieval_file(work / where, RETRIEVAL, name="GSE999999.retrieval.json")
    result = run_fake(tmp_path, bash_at(work, VAR_WRITE))
    assert result.returncode == 2 and "unlisted_file" in result.stderr
    assert checked(tmp_path) == [str(rec.resolve())]


def test_an_unchanged_record_is_not_rechecked_after_every_command(tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    rec = retrieval_file(work, RETRIEVAL, name="GSE999999.retrieval.json")
    assert run_fake(tmp_path, bash_at(work, VAR_WRITE)).returncode == 2
    assert run_fake(tmp_path, bash_at(work, "ls")).returncode == 0
    assert len(checked(tmp_path)) == 1
    rec.write_text(json.dumps({**RETRIEVAL, "notes": ["changed"]}))
    os.utime(rec, ns=(rec.stat().st_atime_ns, rec.stat().st_mtime_ns + 10**9))
    assert run_fake(tmp_path, bash_at(work, "ls")).returncode == 2
    assert len(checked(tmp_path)) == 2


def test_an_old_record_is_not_swept_up_by_an_unrelated_command(tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    rec = retrieval_file(work, RETRIEVAL, name="GSE999999.retrieval.json")
    old = rec.stat().st_mtime - 3600
    os.utime(rec, (old, old))
    assert run_fake(tmp_path, bash_at(work, "ls")).returncode == 0
    assert checked(tmp_path) == []


def test_a_check_that_could_not_run_is_retried(tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    retrieval_file(work, RETRIEVAL, name="GSE999999.retrieval.json")
    assert run_fake(tmp_path, bash_at(work, VAR_WRITE), code=1, stdout="").returncode == 0
    assert run_fake(tmp_path, bash_at(work, "ls")).returncode == 2
    assert len(checked(tmp_path)) == 2


def test_a_built_name_that_turns_up_nowhere_is_reported_unchecked(tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    result = run_fake(tmp_path, bash_at(work, VAR_WRITE))
    assert result.returncode == 0
    assert "cannot resolve" in result.stderr and "additionalContext" in result.stdout
    assert checked(tmp_path) == []


def test_hidden_directories_are_not_scanned(tmp_path):
    work = tmp_path / "work"
    (work / ".venv").mkdir(parents=True)
    retrieval_file(work / ".venv", RETRIEVAL, name="GSE999999.retrieval.json")
    assert run_fake(tmp_path, bash_at(work, "ls")).returncode == 0
    assert checked(tmp_path) == []


# -- onto-mapping: the mapping report check (issue #11, L3) -------------------

MAP_HOOKS = HOOKS.parent.parent / "onto-mapping" / "hooks"
CHECK_MAPS = MAP_HOOKS / "check_mappings.py"
#: The real `oq`, where onto-query is installed (CI's shared env). Only used on
#: reports that fail before any lookup, so no network is touched.
OQ = Path(sys.executable).parent / "oq"
needs_oq = pytest.mark.skipif(not OQ.exists(), reason="onto-query is not installed here")

MAPPING = {
    "schema_version": "1", "id": "r1", "ontology": "uberon",
    "ontology_release": {"ols4": "2026-11-05", "ubergraph": "2026-10-01",
                         "agree": False, "checked": "2026-12-17"},
    "curie": "UBERON:0001225", "label": "cortex of kidney", "unresolved": False,
    "input_read_as": "cortex, under the kidney", "moves_used": ["region"],
    "answered_by": "region", "why_this_not_that": "renal, not cerebral",
    "rejected": [{"curie": "UBERON:0000956", "reason": "brain"}],
}


def mapping_file(tmp_path: Path, recs, name="result.mapping.json") -> Path:
    path = tmp_path / name
    path.write_text(recs if isinstance(recs, str) else json.dumps(recs))
    return path


def fake_oq(tmp_path: Path, code: int, stderr: str = "", verdict: bool = False) -> Path:
    """A stand-in for ``oq``: logs the path it is given, then exits ``code``.
    ``verdict`` prints ``oq check``'s own header for that path first."""
    script = tmp_path / "fake-oq"
    header = ("printf '%s: 1 problem(s)\\n  [0] (r1).label wrong\\n' \"$2\" >&2\n"
              if verdict else "")
    script.write_text("#!/bin/sh\n"
                      f"echo \"$2\" >> {tmp_path / 'checked.log'}\n"
                      "echo '{\"tool\": \"onto-query\"}'\n"
                      f"{header}"
                      f"printf '%s' {json.dumps(stderr)} >&2\n"
                      f"exit {code}\n")
    script.chmod(0o755)
    return script


def run_maps(tmp_path: Path, payload, code=2, stderr="", verdict=True, oq=None):
    oq = oq or fake_oq(tmp_path, code, stderr, verdict)
    return run(CHECK_MAPS, payload, env={
        "OQ_BIN": str(oq), "ONTO_MAPPING_CACHE": str(tmp_path / "state")})


def maps_checked(tmp_path: Path) -> list[str]:
    log = tmp_path / "checked.log"
    return log.read_text().split() if log.exists() else []


def test_a_mapping_verdict_is_sent_back_with_what_to_do(tmp_path):
    path = mapping_file(tmp_path, [MAPPING])
    result = run_maps(tmp_path, write_of(str(path)))
    assert result.returncode == 2
    assert "(r1).label wrong" in result.stderr
    assert "from one `oq term` result" in result.stderr
    assert maps_checked(tmp_path) == [str(path.resolve())]


def test_a_passing_mapping_is_silent(tmp_path):
    path = mapping_file(tmp_path, [MAPPING])
    result = run_maps(tmp_path, write_of(str(path)), code=0, verdict=False)
    assert result.returncode == 0 and result.stderr == "" and result.stdout == ""


def test_a_pass_with_unchecked_lookups_reaches_the_model(tmp_path):
    path = mapping_file(tmp_path, [MAPPING])
    result = run_maps(tmp_path, write_of(str(path)), code=0, verdict=False,
                      stderr="UNCHECKED UBERON:0001225 in uberon: OLS4 unreachable\n")
    assert result.returncode == 0
    ctx = json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]
    assert "UNCHECKED UBERON:0001225" in ctx


@pytest.mark.parametrize("stderr", [
    "usage: oq [-h] ...\noq: error: argument command: invalid choice: 'check'",
    "error: Failed to download distribution",
])
def test_a_mapping_exit_2_that_is_not_the_checkers_verdict_fails_open(tmp_path, stderr):
    path = mapping_file(tmp_path, [MAPPING])
    result = run_maps(tmp_path, write_of(str(path)), stderr=stderr, verdict=False)
    assert result.returncode == 0
    assert "unchecked" in result.stderr and "additionalContext" in result.stdout
    assert "Do not report a mapping" not in result.stderr


def test_a_mapping_checker_that_cannot_run_says_so(tmp_path):
    path = mapping_file(tmp_path, [MAPPING])
    result = run_maps(tmp_path, write_of(str(path)), oq=tmp_path / "no-such-oq")
    assert result.returncode == 0 and "oq check could not run" in result.stderr


def test_a_mapping_that_is_not_json_is_sent_back_without_running_oq(tmp_path):
    path = mapping_file(tmp_path, '[{"id": "r1",')
    result = run_maps(tmp_path, write_of(str(path)))
    assert result.returncode == 2 and "not valid JSON" in result.stderr
    assert maps_checked(tmp_path) == []


def test_a_report_under_another_json_name_is_checked(tmp_path):
    """Models do not always use the skill's name: content decides."""
    for name in ("result.json", "mappings.json", "uberon.json"):
        path = mapping_file(tmp_path, [MAPPING], name=name)
        assert run_maps(tmp_path, write_of(str(path))).returncode == 2
    assert len(maps_checked(tmp_path)) == 3


def test_a_single_report_object_under_another_name_is_checked(tmp_path):
    path = mapping_file(tmp_path, MAPPING, name="answer.json")
    assert run_maps(tmp_path, write_of(str(path))).returncode == 2


@pytest.mark.parametrize("name,body", [
    ("notes.json", {"a": 1}),
    ("picks.json", {"schema_version": "1", "picks": []}),   # one shared key is not enough
    ("broken.json", "[{"),                                  # not JSON, not named as a report
    ("mapping.json.bak", [MAPPING]),
    ("notes.md", [MAPPING]),
])
def test_a_file_that_is_not_a_report_is_left_alone(tmp_path, name, body):
    path = mapping_file(tmp_path, body, name=name)
    result = run_maps(tmp_path, write_of(str(path)))
    assert result.returncode == 0 and result.stderr == ""
    assert maps_checked(tmp_path) == []


@pytest.mark.parametrize("rel", ["a/r.json", "a/b/r.mapping.json", "a/b/c/r.json"])
def test_a_report_a_script_writes_below_the_cwd_is_found(tmp_path, rel):
    path = tmp_path / rel
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps([MAPPING]))
    payload = {"tool_name": "Bash", "cwd": str(tmp_path),
               "tool_input": {"command": "python3 make_report.py"}}
    assert run_maps(tmp_path, payload).returncode == 2
    assert maps_checked(tmp_path) == [str(path.resolve())]


def test_the_scan_reads_a_non_report_json_only_once(tmp_path):
    other = mapping_file(tmp_path, {"a": 1}, name="data.json")
    ls = {"tool_name": "Bash", "cwd": str(tmp_path), "tool_input": {"command": "ls"}}
    assert run_maps(tmp_path, ls).returncode == 0
    state = json.loads((tmp_path / "state" / "hook-checked.json").read_text())
    assert str(other.resolve()) in state


def test_a_relative_mapping_path_resolves_against_the_hook_cwd(tmp_path):
    mapping_file(tmp_path, [MAPPING])
    payload = {**write_of("result.mapping.json"), "cwd": str(tmp_path)}
    assert run_maps(tmp_path, payload).returncode == 2


def test_a_bash_heredoc_of_a_mapping_is_checked(tmp_path):
    path = mapping_file(tmp_path, [MAPPING])
    payload = {"tool_name": "Bash", "cwd": str(tmp_path), "tool_input": {
        "command": f"cat > {path.name} <<'EOF'\n[]\nEOF"}}
    assert run_maps(tmp_path, payload).returncode == 2


def test_a_shell_built_mapping_name_is_found_by_the_scan(tmp_path):
    mapping_file(tmp_path, [MAPPING], name="r1.mapping.json")
    payload = {"tool_name": "Bash", "cwd": str(tmp_path), "tool_input": {
        "command": 'ID=r1\nOUT="${ID}.mapping.json"\ncat > "$OUT" <<EOF\n[]\nEOF'}}
    result = run_maps(tmp_path, payload)
    assert result.returncode == 2
    assert maps_checked(tmp_path) == [str((tmp_path / "r1.mapping.json").resolve())]


def test_an_unchanged_mapping_is_not_rechecked_after_later_commands(tmp_path):
    mapping_file(tmp_path, [MAPPING])
    ls = {"tool_name": "Bash", "cwd": str(tmp_path), "tool_input": {"command": "ls"}}
    assert run_maps(tmp_path, ls).returncode == 2
    assert run_maps(tmp_path, ls).returncode == 0
    assert len(maps_checked(tmp_path)) == 1


def test_a_bash_command_naming_no_mapping_is_ignored(tmp_path):
    payload = {"tool_input": {"command": "ls -la && echo mapping.json"}}
    result = run(CHECK_MAPS, payload, env={
        "OQ_BIN": "/nonexistent", "ONTO_MAPPING_CACHE": str(tmp_path / "state")})
    assert result.returncode == 0 and result.stderr == "" and result.stdout == ""


@pytest.mark.parametrize(
    "payload",
    ["", "not json at all", "[]", "{}", '{"tool_input": {}}', '{"tool_input": null}',
     '{"tool_input": {"file_path": 3}}'],
)
def test_malformed_input_does_not_block_a_mapping_write(payload):
    assert run(CHECK_MAPS, payload).returncode == 0


def test_the_mapping_manifest_runs_after_the_write():
    manifest = json.loads((MAP_HOOKS / "hooks.json").read_text())
    (entry,) = manifest["hooks"]["PostToolUse"]
    assert set(manifest["hooks"]) == {"PostToolUse", "Stop"}
    assert {"Write", "Edit", "MultiEdit", "Bash"} <= set(entry["matcher"].split("|"))
    (hook,) = entry["hooks"]
    assert hook["command"].endswith('/hooks/check_mappings.py"')
    assert "${CLAUDE_PLUGIN_ROOT}" in hook["command"]
    assert CHECK_MAPS.is_file()


def test_the_hook_pins_the_same_onto_query_as_the_skill():
    skill = (MAP_HOOKS.parent / "skills" / "map-to-ontology" / "SKILL.md").read_text()
    hook = CHECK_MAPS.read_text()
    tag = re.search(r"pkg-onto-query--v[\d.]+", hook).group(0)
    assert tag in skill


@needs_oq
def test_the_real_checker_flags_a_misshapen_report_without_a_lookup(tmp_path):
    path = mapping_file(tmp_path, [{**MAPPING, "curie": None}])
    result = run_maps(tmp_path, write_of(str(path)), oq=OQ)
    assert result.returncode == 2
    assert "(r1).curie: must not be null when unresolved is false" in result.stderr


# -- the Stop backstop: a flag can be ignored, a failing report cannot be left

def stop_payload(session="s1", active=False):
    return {"hook_event_name": "Stop", "session_id": session, "stop_hook_active": active}


def write_in(path: Path, session="s1") -> dict:
    return {**write_of(str(path)), "session_id": session}


def test_a_report_left_failing_blocks_the_stop_with_its_problems(tmp_path):
    path = mapping_file(tmp_path, [MAPPING])
    assert run_maps(tmp_path, write_in(path)).returncode == 2
    result = run_maps(tmp_path, stop_payload())
    assert result.returncode == 2
    assert "still fails `oq check`" in result.stderr and "(r1).label wrong" in result.stderr
    assert maps_checked(tmp_path) == [str(path.resolve())] * 2


def test_a_report_fixed_since_lets_the_stop_through(tmp_path):
    path = mapping_file(tmp_path, [MAPPING])
    run_maps(tmp_path, write_in(path))
    path.write_text(json.dumps([{**MAPPING, "label": "cortex of kidney "}]))
    result = run_maps(tmp_path, stop_payload(), code=0, verdict=False)
    assert result.returncode == 0
    assert run_maps(tmp_path, stop_payload()).returncode == 0   # and it is forgotten


def test_a_report_passing_on_a_later_write_is_forgotten(tmp_path):
    path = mapping_file(tmp_path, [MAPPING])
    run_maps(tmp_path, write_in(path))
    run_maps(tmp_path, write_in(path), code=0, verdict=False)
    assert run_maps(tmp_path, stop_payload()).returncode == 0


def test_the_stop_never_blocks_twice_in_a_row(tmp_path):
    path = mapping_file(tmp_path, [MAPPING])
    run_maps(tmp_path, write_in(path))
    assert run_maps(tmp_path, stop_payload(active=True)).returncode == 0


def test_another_sessions_failing_report_does_not_block(tmp_path):
    path = mapping_file(tmp_path, [MAPPING])
    run_maps(tmp_path, write_in(path, session="other"))
    assert run_maps(tmp_path, stop_payload(session="s1")).returncode == 0


def test_a_deleted_failing_report_does_not_block(tmp_path):
    path = mapping_file(tmp_path, [MAPPING])
    run_maps(tmp_path, write_in(path))
    path.unlink()
    assert run_maps(tmp_path, stop_payload()).returncode == 0


def test_a_checker_that_cannot_run_at_stop_does_not_block(tmp_path):
    path = mapping_file(tmp_path, [MAPPING])
    run_maps(tmp_path, write_in(path))
    result = run_maps(tmp_path, stop_payload(), oq=tmp_path / "no-such-oq")
    assert result.returncode == 0 and "could not run" in result.stderr


def test_a_stop_with_nothing_written_is_silent(tmp_path):
    result = run_maps(tmp_path, stop_payload())
    assert result.returncode == 0 and result.stderr == "" and maps_checked(tmp_path) == []


def test_the_mapping_manifest_wires_the_stop_backstop():
    manifest = json.loads((MAP_HOOKS / "hooks.json").read_text())
    (entry,) = manifest["hooks"]["Stop"]
    (hook,) = entry["hooks"]
    assert hook["command"].endswith('/hooks/check_mappings.py"')
