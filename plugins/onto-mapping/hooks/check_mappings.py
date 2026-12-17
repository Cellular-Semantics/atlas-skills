#!/usr/bin/env python3
"""Check a map-to-ontology report straight after it is written.

A mapping is a CURIE with a label beside it. A CURIE typed from memory, one
digit off, imported into the ontology rather than defined by it, or carrying a
label copied from the input reads perfectly well and is wrong, and anything
built on the report inherits it. This runs ``oq check`` on the file: the report
schema, then every CURIE against OLS4 (a term of the report's ontology, not
obsolete, in that ontology's own namespace, and carrying the label written
beside it). Problems go back to the model by record and field, so the report
is fixed before anything is said from it.

It does not stop the write: a PostToolUse hook runs after the file is on
disk, and it checks exactly what was written rather than a replay of an edit.
Exit 2 sends stderr back to the model.

A flag can be read and ignored, so the same script is also the plugin's Stop
hook (``on_stop``): a report this session left failing is checked again, and if
it still fails the model is sent back once to fix it.

Not seen: a report a script writes outside the cwd or into a hidden directory,
under a name the command never spells out. SKILL.md has the model run ``oq
check`` itself, which covers it.

Self-scoping: it acts only on a report: a file whose name ends in
``.mapping.json``, or any ``.json`` whose content is a report (objects carrying
at least ``MIN_KEYS`` of a report's keys), because a model does not always use
the skill's name for the file. That is the path of a Write/Edit/MultiEdit, or,
after a Bash command (a heredoc, redirection or script writes the file without
any of those tools), each such path the command names literally plus every
report under the cwd (``SCAN_DEPTH`` levels: the cwd and three below, hidden
and package directories skipped) changed in the last ``FRESH_SECONDS``. The scan is what catches a name built in
the shell (``OUT="${ID}.mapping.json"; cat > "$OUT"``), which the command text
does not spell out. A small state file (``hook-checked.json`` in
``$ONTO_MAPPING_CACHE``, default ``~/.cache/onto-mapping``) remembers each
report's mtime and size when checked, so an unchanged report is not re-checked
after every later command. A name the command builds that turns up nowhere is
reported as unchecked, not skipped.

The checking is ``oq check``, in onto-query, where it is unit-tested. This is
a shim. ``OQ_BIN`` points it at a local install instead of the pinned release,
as it does for the skill.

Exit codes:
    0 -- not a report, a report that passes, or a check that could not run.
         Exit 0 stderr never reaches the model, so "unchecked" is also sent as
         ``additionalContext`` on stdout, which does.
    2 -- a report that fails (including one that is not JSON); the file is
         written, and Claude sees stderr. A checker's exit 2 counts only with
         ``oq check``'s own header, ``<path>: N problem(s)``, on stderr: uvx,
         argparse and oq's own argument errors also exit 2.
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
PACKAGE = "https://github.com/Cellular-Semantics/atlas-skills/archive/refs/tags/pkg-onto-query--v0.5.0.tar.gz#subdirectory=packages/onto-query"

SUFFIX = ".mapping.json"


BASH_PATH = re.compile(r"""[^\s'"<>|;&()=]+\.json""")
#: Keys only a map-to-ontology report carries together. A .json under another
#: name holding objects with at least ``MIN_KEYS`` of them is checked too: the
#: name is the skill's convention, and a report written as ``mappings.json``
#: or ``uberon.json`` is no less a report.
REPORT_KEYS = {"schema_version", "ontology_release", "curie", "answered_by", "moves_used",
               "why_this_not_that", "rejected", "input_read_as", "unresolved"}
MIN_KEYS = 3
#: A JSON file larger than this is not read to see whether it is a report.
SNIFF_BYTES = 5_000_000
#: Directories the scan never enters.
SKIP_DIRS = {"node_modules", "__pycache__", "site-packages"}
#: A report changed this recently, under the cwd, is checked after any Bash command.
FRESH_SECONDS = 900
SCAN_DEPTH = 4
STATE_NAME = "hook-checked.json"
#: The state's key for reports whose last verdict was a fail, per session.
FAILING = "failing"


def report_paths(hook_input: dict) -> list[str]:
    tool_input = hook_input.get("tool_input") or {}
    if not isinstance(tool_input, dict):
        return []
    command = tool_input.get("command")
    if isinstance(command, str):
        return list(dict.fromkeys(BASH_PATH.findall(command)))
    file_path = tool_input.get("file_path") or tool_input.get("path") or ""
    if isinstance(file_path, str) and file_path.endswith(".json"):
        return [file_path]
    return []


def fresh_reports(root: Path, now: float) -> list[Path]:
    """Reports under ``root`` (``SCAN_DEPTH`` levels, hidden dirs skipped) changed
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
                        if not e.name.startswith(".") and e.name not in SKIP_DIRS:
                            nxt.append(Path(e.path))
                    elif e.name.endswith(".json") and now - e.stat().st_mtime <= FRESH_SECONDS:
                        found.append(Path(e.path))
                except OSError:
                    continue
        level = nxt
    return found


def is_report(path: Path) -> bool:
    """A ``.mapping.json`` always (even one that is not JSON: that is a fault to
    send back). Any other ``.json`` when it parses as a report or a list of them."""
    if path.name.endswith(SUFFIX):
        return True
    try:
        if path.stat().st_size > SNIFF_BYTES:
            return False
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    items = data if isinstance(data, list) else [data]
    return any(isinstance(d, dict) and len(REPORT_KEYS & d.keys()) >= MIN_KEYS
               for d in items[:50])


def state_path() -> Path:
    override = os.environ.get("ONTO_MAPPING_CACHE", "").strip()
    base = Path(override) if override else Path.home() / ".cache" / "onto-mapping"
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
    """Whether stderr carries ``oq check``'s own header for this file."""
    return re.search(rf"^{re.escape(str(path))}: [1-9]\d* problem\(s\)$",
                     stderr, re.M) is not None


def check_file(path: Path) -> tuple[int, str, str]:
    """``(exit code, problems for the model, unchecked notice)`` for one file."""
    try:
        json.loads(path.read_text())
    except ValueError as exc:
        return 2, (f"{path} is not valid JSON ({exc}). Write the whole report again "
                   "as a JSON list of report objects, then it can be checked.\n"), ""
    except OSError:
        return 0, "", ""

    local = os.environ.get("OQ_BIN", "").strip()
    command = [local] if local else ["uvx", "-q", "--from", PACKAGE, "oq"]
    try:
        proc = subprocess.run([*command, "check", str(path)],
                              capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired) as exc:
        # A checker that cannot run must not look like a checker that passed.
        return 0, "", (f"oq check could not run ({exc}); the terms in {path} "
                       "are unchecked")
    if proc.returncode == 0:
        # Pass, possibly with lookups that could not run: say so.
        return 0, "", (proc.stderr if "UNCHECKED" in proc.stderr else "")
    if proc.returncode != 2 or not is_verdict(proc.stderr, path):
        # Not a verdict on the file: the checker itself failed. uvx and argparse exit 2
        # too (no network, the pinned tag not published yet, an install without
        # `check`), so exit 2 counts only with the checker's own header beside it.
        return 0, "", (f"oq check failed (exit {proc.returncode}); the terms in "
                       f"{path} are unchecked\n{proc.stderr}")
    return 2, proc.stderr + (
        "Fix the report from the lookups' own output: take each CURIE and its label "
        "together from one `oq term` result, in the ontology the report names. Do not "
        "report a mapping that fails this check.\n"), ""


def failing_in(state: dict, hook_input: dict) -> dict:
    """This session's reports whose last verdict was a fail: ``{path: stamp}``.
    Kept per session, so a report another session left failing never blocks
    this one from finishing."""
    session = hook_input.get("session_id")
    session = session if isinstance(session, str) and session else "-"
    sessions = state.setdefault(FAILING, {})
    if not isinstance(sessions, dict):
        sessions = state[FAILING] = {}
    return sessions.setdefault(session, {})


def on_stop(hook_input: dict) -> int:
    """Stop: a report this session wrote that still fails sends the model back.

    The PostToolUse check only flags; a model can read the flag and report the
    mapping anyway. This is the backstop: a report whose last verdict was a fail
    is checked again (whatever route rewrote it since), and one that still fails
    blocks the stop once, with the problems. ``stop_hook_active`` is set when
    the model is already continuing because of a Stop hook, and then this lets
    it stop, so it can never loop.
    """
    if hook_input.get("stop_hook_active"):
        return 0
    state = load_state()
    failing = failing_in(state, hook_input)
    if not failing:
        return 0
    problems, notices = [], []
    for name in list(failing):
        path = Path(name)
        if not path.is_file():
            failing.pop(name)
            continue
        rc, bad, unchecked = check_file(path)
        if rc == 2:
            failing[name] = stamp(path)
            problems.append(bad)
        else:
            failing.pop(name)
            if unchecked:
                notices.append(unchecked)
    save_state(state)
    if problems:
        sys.stderr.write(
            "A mapping report written in this session still fails `oq check`. Fix it "
            "before you finish: correct each problem below from a lookup's own output, "
            "or, where no term survives, mark the record unresolved and say why. Do not "
            "present a failing mapping as an answer.\n\n" + "".join(problems))
        return 2
    if notices:
        sys.stderr.write("\n".join(notices) + "\n")
    return 0


def main() -> int:
    try:
        hook_input = json.loads(sys.stdin.read())
    except (json.JSONDecodeError, OSError):
        return 0
    if not isinstance(hook_input, dict):
        return 0
    if hook_input.get("hook_event_name") == "Stop":
        return on_stop(hook_input)

    cwd = hook_input.get("cwd")
    cwd = Path(cwd) if isinstance(cwd, str) and cwd else None
    tool_input = hook_input.get("tool_input")
    is_bash = isinstance(tool_input, dict) and isinstance(tool_input.get("command"), str)

    named: list[Path] = []
    unresolved: list[str] = []
    for file_path in report_paths(hook_input):
        path = Path(file_path)
        if not path.is_absolute() and cwd is not None:
            path = cwd / path
        if path.is_file():
            if is_report(path):
                named.append(path.resolve())
        elif is_bash and file_path.endswith(SUFFIX) and any(ch in file_path for ch in "$`*?{"):
            unresolved.append(file_path)

    state = load_state()
    targets = list(named)
    scanned_other = False
    if is_bash and cwd is not None and cwd.is_dir():
        for path in fresh_reports(cwd, time.time()):
            path = path.resolve()
            if path in targets or state.get(str(path)) == stamp(path):
                continue
            if is_report(path):
                targets.append(path)
            else:
                # Remember a JSON file that is not a report, so it is not read again
                # after every command until it changes.
                state[str(path)] = stamp(path)
                scanned_other = True
    if unresolved and len(targets) == len(named):
        # The command built a report's name and nothing new turned up: say so.
        notices = [f"the command names {', '.join(unresolved)}, which the hook cannot "
                   "resolve, and no report changed under the cwd; run `oq check` "
                   "on the report yourself, it is unchecked"]
    else:
        notices = []

    failing = failing_in(state, hook_input)
    code, problems = 0, []
    for path in targets:
        rc, bad, unchecked = check_file(path)
        if rc == 2 or not unchecked:
            # A verdict: pass or fail. A check that could not run is retried next time.
            state[str(path)] = stamp(path)
        if rc == 2:
            failing[str(path)] = stamp(path)
        elif not unchecked:
            failing.pop(str(path), None)
        code = max(code, rc)
        if bad:
            problems.append(bad)
        if unchecked:
            notices.append(unchecked)

    if targets or scanned_other:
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
