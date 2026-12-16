#!/usr/bin/env python3
"""Check a .gene-records.json straight after it is written.

A record names a gene by ID and official symbol. An ID typed from memory, a
symbol copied from the source's wording, or a human gene in a mouse record
reads perfectly well and is wrong, and anything built on the file inherits
it. This runs ``gene-id check`` on the file: the schema, then every gene
against Translator NodeNormalization (exists and is current, official
symbol, species within the record's taxon) and against the log of IDs
``gene-id resolve`` returned. Problems go back to the model by record and
field, so the file is fixed before anything is said from it.

It does not stop the write: a PostToolUse hook runs after the file is on
disk, and it checks exactly what was written rather than a replay of an edit.
Exit 2 sends stderr back to the model.

Self-scoping: it acts only on a file whose name ends in ``.gene-records.json``:
the path of a Write/Edit/MultiEdit, or, after a Bash command (a heredoc or
redirection writes the file without any of those tools), each such path the
command names literally plus every record under the cwd (two levels down)
changed in the last ``FRESH_SECONDS``. The scan is what catches a name built in
the shell (``OUT="${SYMBOL}.gene-records.json"; cat > "$OUT"``), which the
command text does not spell out. A small state file (``hook-checked.json`` in
``$GENE_IDENTITY_CACHE``, default ``~/.cache/gene-identity``) remembers each
record's mtime and size when checked, so an unchanged record is not re-checked
after every later command. A name the command builds that turns up nowhere is
reported as unchecked, not skipped.

The checking is ``gene-id check``, in the package, where it is unit-tested.
This is a shim. ``GENE_ID_BIN`` points it at a local install instead of the
pinned release, for iterating on the checker.

Exit codes:
    0 -- not a records file, a file that passes, or a check that could not
         run. Exit 0 stderr never reaches the model, so "unchecked" is also
         sent as ``additionalContext`` on stdout, which does.
    2 -- a file that fails (including one that is not JSON); the file is
         written, and Claude sees stderr. A checker's exit 2 counts only with
         ``check``'s own header, ``<path>: N problem(s)``, on stderr: uvx and
         argparse also exit 2.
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
PACKAGE = "https://github.com/Cellular-Semantics/atlas-skills/archive/refs/tags/pkg-gene-identity--v0.3.1.tar.gz#subdirectory=packages/gene-identity"

SUFFIX = ".gene-records.json"


BASH_PATH = re.compile(r"""[^\s'"<>|;&()=]+\.gene-records\.json""")
#: A record changed this recently, under the cwd, is checked after any Bash command.
FRESH_SECONDS = 900
SCAN_DEPTH = 2
STATE_NAME = "hook-checked.json"


def records_paths(hook_input: dict) -> list[str]:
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
    override = os.environ.get("GENE_IDENTITY_CACHE", "").strip()
    base = Path(override) if override else Path.home() / ".cache" / "gene-identity"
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


def is_verdict(stderr: str, path: Path) -> bool:
    """Whether stderr carries ``gene-id check``'s own header for this file."""
    return re.search(rf"^{re.escape(str(path))}: [1-9]\d* problem\(s\)$",
                     stderr, re.M) is not None


def check_file(path: Path) -> tuple[int, str, str]:
    """``(exit code, problems for the model, unchecked notice)`` for one file."""
    try:
        json.loads(path.read_text())
    except ValueError as exc:
        return 2, (f"{path} is not valid JSON ({exc}). Write the whole record again "
                   "as a JSON array, then it can be checked.\n"), ""
    except OSError:
        return 0, "", ""

    local = os.environ.get("GENE_ID_BIN", "").strip()
    command = [local] if local else ["uvx", "-q", "--from", PACKAGE, "gene-id"]
    try:
        proc = subprocess.run([*command, "check", str(path)],
                              capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired) as exc:
        # A checker that cannot run must not look like a checker that passed.
        return 0, "", (f"gene-id check could not run ({exc}); the genes in {path} "
                       "are unchecked")
    if proc.returncode == 0:
        # Pass, possibly with lookups that could not run: say so.
        return 0, "", (proc.stderr if "UNCHECKED" in proc.stderr else "")
    if proc.returncode != 2 or not is_verdict(proc.stderr, path):
        # Not a verdict on the file: the checker itself failed. uvx and argparse exit 2
        # too (no network, the pinned tag not published yet, an install without
        # `check`), so exit 2 counts only with the checker's own header beside it.
        return 0, "", (f"gene-id check failed (exit {proc.returncode}); the genes in "
                       f"{path} are unchecked\n{proc.stderr}")
    return 2, proc.stderr + (
        "Fix the records from the lookup's own output: take each ncbi_gene_id and the "
        "gene's official symbol (`label`) from `gene-id resolve`, in a species within the "
        "record's taxon. Do not report a record that fails this check.\n"), ""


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
                   "resolve, and no record changed under the cwd; run `gene-id check` "
                   "on the record yourself, it is unchecked"]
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
