#!/usr/bin/env python3
"""Check a .retrieval.json straight after it is written.

A retrieval record says which files were chosen from a deposit and what the loaded
h5ad holds. A file name that was never in the listing, a counts claim on a normalised
matrix, a login-walled file reported as loaded or a shape that is not the h5ad's reads
perfectly well and is wrong, and anything built on the record inherits it. This runs
``dataset-retrieval check`` on the file: the schema, then every file name and url
against the listings ``list-files`` printed here, the record's own consistency, and
the h5ad it describes (shape, matrix kind, gene id type, sha256). Problems go back to
the model by field, so the record is fixed before anything is said from it.

It does not stop the write: a PostToolUse hook runs after the file is on disk, and it
checks exactly what was written rather than a replay of an edit. Exit 2 sends stderr
back to the model.

Self-scoping: it acts only on a file whose name ends in ``.retrieval.json``: the path
of a Write/Edit/MultiEdit, or, after a Bash command (a heredoc or redirection writes
the file without any of those tools), each such path the command names literally
plus every record under the cwd (two levels down) changed in the last
``FRESH_SECONDS``. The scan is what catches a name built in the shell
(``OUT="${ACC}.retrieval.json"; cat > "$OUT"``), which the command text does not
spell out. A small state file (``hook-checked.json`` in ``$DATASET_RETRIEVAL_CACHE``,
default ``~/.cache/dataset-retrieval``) remembers each record's mtime and size when
checked, so an unchanged record is not re-checked after every later command. A name
the command builds that turns up nowhere is reported as unchecked, not skipped.

The checking is ``dataset-retrieval check``, in the package, where it is unit-tested.
This is a shim. ``DATASET_RETRIEVAL_BIN`` points it at a local install instead of the
pinned release, for iterating on the checker.

Exit codes:
    0 -- not a retrieval record, a file that passes, or a check that could not run.
         Exit 0 stderr never reaches the model, so "unchecked" is also sent as
         ``additionalContext`` on stdout, which does.
    2 -- a file that fails (including one that is not JSON); the file is written,
         and Claude sees stderr. A checker's exit 2 counts only when its stdout is
         ``check``'s JSON with ``ok: false``: uvx and argparse also exit 2.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

# One literal, not two concatenated: the release tooling finds pins by pattern.
PACKAGE = "https://github.com/Cellular-Semantics/atlas-skills/archive/refs/tags/pkg-dataset-retrieval--v0.3.0.tar.gz#subdirectory=packages/dataset-retrieval"

SUFFIX = ".retrieval.json"


BASH_PATH = re.compile(r"""[^\s'"<>|;&()=]+\.retrieval\.json""")
#: A record changed this recently, under the cwd, is checked after any Bash command.
FRESH_SECONDS = 900
SCAN_DEPTH = 2
STATE_NAME = "hook-checked.json"


def records_paths(hook_input: dict) -> list[str]:
    """Paths named by the tool call: a Write/Edit's path, or a Bash command's literals."""
    tool_input = hook_input.get("tool_input") or {}
    if not isinstance(tool_input, dict):
        return []
    command = tool_input.get("command")
    if isinstance(command, str):
        return list(dict.fromkeys(BASH_PATH.findall(command)))
    file_path = tool_input.get("file_path") or tool_input.get("path") or ""
    if isinstance(file_path, str) and file_path.endswith(SUFFIX):
        return [file_path]
    return []


def fresh_records(root: Path, now: float) -> list[Path]:
    """Records under ``root`` (``SCAN_DEPTH`` levels, hidden dirs skipped) changed
    within ``FRESH_SECONDS``."""
    found: list[Path] = []
    level = [root]
    for _ in range(SCAN_DEPTH):
        nxt: list[Path] = []
        for d in level:
            try:
                entries = list(os.scandir(d))
            except OSError:
                continue
            for e in entries:
                try:
                    if e.is_dir(follow_symlinks=False):
                        if not e.name.startswith("."):
                            nxt.append(Path(e.path))
                    elif e.name.endswith(SUFFIX) and now - e.stat().st_mtime <= FRESH_SECONDS:
                        found.append(Path(e.path))
                except OSError:
                    continue
        level = nxt
    return found


def state_path() -> Path:
    override = os.environ.get("DATASET_RETRIEVAL_CACHE", "").strip()
    base = Path(override) if override else Path.home() / ".cache" / "dataset-retrieval"
    return base / STATE_NAME


def load_state() -> dict:
    try:
        state = json.loads(state_path().read_text())
    except (OSError, ValueError):
        return {}
    return state if isinstance(state, dict) else {}


def save_state(state: dict) -> None:
    try:
        path = state_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(state))
    except OSError:
        pass


def stamp(path: Path) -> list[int] | None:
    try:
        st = path.stat()
    except OSError:
        return None
    return [st.st_mtime_ns, st.st_size]


def is_verdict(stdout: str) -> bool:
    """Whether stdout is ``check``'s own report of a failing record."""
    try:
        report = json.loads(stdout)
    except ValueError:
        return False
    return (isinstance(report, dict) and report.get("ok") is False
            and isinstance(report.get("problems"), list) and bool(report["problems"]))


def check_file(path: Path) -> tuple[int, str, str]:
    """``(exit code, problems for the model, unchecked notice)`` for one file."""
    try:
        json.loads(path.read_text())
    except ValueError as exc:
        return 2, (f"{path} is not valid JSON ({exc}). Write the whole record again "
                   "as one JSON object, then it can be checked.\n"), ""
    except OSError:
        return 0, "", ""

    local = os.environ.get("DATASET_RETRIEVAL_BIN", "").strip()
    command = [local] if local else [
        "uvx", "-q", "--from", f"dataset-retrieval @ {PACKAGE}", "dataset-retrieval"]
    try:
        proc = subprocess.run([*command, "check", str(path)],
                              capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired) as exc:
        # A checker that cannot run must not look like a checker that passed.
        return 0, "", (f"dataset-retrieval check could not run ({exc}); the record "
                       f"{path} is unchecked")
    if proc.returncode == 0:
        # Pass, possibly with checks that could not run: say so.
        return 0, "", (proc.stderr if "UNCHECKED" in proc.stderr else "")
    if proc.returncode != 2 or not is_verdict(proc.stdout):
        # Not a verdict on the file: the checker itself failed. uvx and argparse exit 2
        # too (no network, the pinned tag not published yet, an install without
        # `check`), so exit 2 counts only with the checker's own JSON beside it.
        return 0, "", (f"dataset-retrieval check failed (exit {proc.returncode}); the "
                       f"record {path} is unchecked\n{proc.stderr}")
    return 2, proc.stderr + (
        "Fix the record from the tools' own output: take every file name and url from "
        "`dataset-retrieval list-files`, and `output` and `qc` from `load` and `qc` on the "
        "h5ad. Do not report a record that fails this check.\n"), ""


def main() -> int:
    try:
        hook_input = json.loads(sys.stdin.read())
    except (json.JSONDecodeError, OSError):
        return 0
    if not isinstance(hook_input, dict):
        return 0

    cwd = hook_input.get("cwd")
    cwd = Path(cwd) if isinstance(cwd, str) and cwd else None
    tool_input = hook_input.get("tool_input")
    is_bash = isinstance(tool_input, dict) and isinstance(tool_input.get("command"), str)

    named: list[Path] = []
    unresolved: list[str] = []
    for file_path in records_paths(hook_input):
        path = Path(file_path)
        if not path.is_absolute() and cwd is not None:
            path = cwd / path
        if path.is_file():
            named.append(path.resolve())
        elif is_bash and any(ch in file_path for ch in "$`*?{"):
            unresolved.append(file_path)

    state = load_state()
    targets = list(named)
    if is_bash and cwd is not None and cwd.is_dir():
        for path in fresh_records(cwd, time.time()):
            path = path.resolve()
            if path not in targets and state.get(str(path)) != stamp(path):
                targets.append(path)
    if unresolved and len(targets) == len(named):
        # The command built a record's name and nothing new turned up: say so.
        notices = [f"the command names {', '.join(unresolved)}, which the hook cannot "
                   "resolve, and no record changed under the cwd; run `dataset-retrieval "
                   "check` on the record yourself, it is unchecked"]
    else:
        notices = []

    code, problems = 0, []
    for path in targets:
        rc, bad, unchecked = check_file(path)
        if rc == 2 or not unchecked:
            # A verdict: pass or fail. A check that could not run is retried next time.
            state[str(path)] = stamp(path)
        code = max(code, rc)
        if bad:
            problems.append(bad)
        if unchecked:
            notices.append(unchecked)

    if targets:
        save_state(state)
    if code == 2:
        sys.stderr.write("".join(problems))
        return 2
    if notices:
        text = "\n".join(notices)
        sys.stderr.write(text if text.endswith("\n") else text + "\n")
        # Exit-0 stderr is not shown to the model; additionalContext is.
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PostToolUse", "additionalContext": text}}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
