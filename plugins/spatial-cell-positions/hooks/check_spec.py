#!/usr/bin/env python3
"""Check a conversion spec straight after it is written.

A spec is where every judgement about a spatial source is written down, and the
errors in one read perfectly well: a column name that is nearly right, an axis
order copied from the file instead of from `inspect`, a filter on a label. This
runs ``cell-positions check-spec --columns`` on the file: the schema, the
cross-field rules (one primary source, CCF block present, no filter on a label
column), and that every column the spec names is in its source file's header.
Problems go back to the model. An unresolved assumption is not a problem here
(SKILL.md says to save one while the user is asked); it comes back as context,
and ``convert`` is what refuses it.

Self-scoping: a Write/Edit/MultiEdit of a file named ``spec.json`` (or ending
``.spec.json``) whose JSON has ``spec_version``, or a Bash command that writes
one (not one that reads it, nor the CLI's own calls). Anything else passes.

The checking is in the package, where it is tested. ``CELL_POSITIONS_BIN``
points this at a local install instead of the pinned release.

Exit codes:
    0 -- not a spec, a spec that passes, or a check that could not run (said
         on stdout as additionalContext, since exit-0 stderr is not shown)
    2 -- a spec with problems; Claude sees stderr
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

# One literal: the release tooling finds pins by pattern.
PACKAGE = "https://github.com/Cellular-Semantics/atlas-skills/archive/refs/tags/pkg-cell-positions--v0.1.0.tar.gz#subdirectory=packages/cell-positions"

BASH_PATH = re.compile(r"""[^\s'"<>|;&()=]*spec\.json""")
#: A Bash command is only checked when it can have written the spec: reading
#: one, or the CLI's own check-spec / convert, would just repeat the check.
BASH_WRITES = re.compile(r">|\btee\b|\bsed\s+(?:\S+\s+)*-i|\b(?:cp|mv)\b|json\.dump\(|\.write_text\(|open\([^)]*['\"][wax+]")
SEGMENTS = re.compile(r"\s*(?:&&|\|\||;|\|(?!&))\s*")


def bash_writes_spec(command: str) -> list[str]:
    names = []
    for segment in SEGMENTS.split(command):
        if any(Path(w).name == "cell-positions" for w in segment.split()):
            continue
        if BASH_WRITES.search(segment):
            names += BASH_PATH.findall(segment)
    return names


def is_spec(path: Path) -> bool:
    if not (path.name == "spec.json" or path.name.endswith(".spec.json")) or not path.is_file():
        return False
    try:
        return "spec_version" in json.loads(path.read_text())
    except (ValueError, OSError):
        return True  # named like a spec but not JSON: check-spec will say so


def spec_paths(data: dict) -> list[Path]:
    tool_input = data.get("tool_input") or {}
    if not isinstance(tool_input, dict):
        return []
    cwd = data.get("cwd") if isinstance(data.get("cwd"), str) else None
    command = tool_input.get("command")
    names = bash_writes_spec(command) if isinstance(command, str) else [tool_input.get("file_path") or ""]
    out = []
    for n in dict.fromkeys(names):
        if not n:
            continue
        p = Path(n)
        if not p.is_absolute() and cwd:
            p = Path(cwd) / p
        if is_spec(p):
            out.append(p)
    return out


def main() -> int:
    try:
        data = json.loads(sys.stdin.read())
    except (json.JSONDecodeError, OSError):
        return 0
    if not isinstance(data, dict):
        return 0
    paths = spec_paths(data)
    if not paths:
        return 0
    local = os.environ.get("CELL_POSITIONS_BIN", "").strip()
    base = [local] if local else ["uvx", "-q", "--from", PACKAGE, "cell-positions"]
    problems, notices = [], []
    # The session's cwd: the CLI resolves the data root (datasets/data, or
    # $CELL_POSITIONS_DATA, inherited) from there, as convert will.
    cwd = data.get("cwd") if isinstance(data.get("cwd"), str) and Path(data["cwd"]).is_dir() else None
    for p in paths:
        try:
            proc = subprocess.run([*base, "check-spec", str(p), "--columns"], capture_output=True, text=True,
                                  timeout=120, cwd=cwd)
        except (OSError, subprocess.TimeoutExpired) as exc:
            notices.append(f"cell-positions check-spec could not run ({exc}); {p} is unchecked")
            continue
        try:
            result = json.loads(proc.stdout)
        except ValueError:
            notices.append(f"cell-positions check-spec failed (exit {proc.returncode}); {p} is unchecked\n{proc.stderr[-800:]}")
            continue
        if proc.returncode == 2:
            problems.append(f"{p}:\n" + "\n".join(f"  - {x}" for x in result.get("problems", [])))
        for u in result.get("unchecked", []):
            notices.append(f"{p}: {u}")
        # Open assumptions are allowed in a saved spec (the user is being asked);
        # convert refuses until they are settled, so say so rather than fail.
        for u in result.get("unresolved", []):
            notices.append(f"{p}: {u} convert will refuse this spec until it is settled.")
    if problems:
        sys.stderr.write("The conversion spec has problems. Fix the spec before converting:\n"
                         + "\n".join(problems) + "\n")
        return 2
    if notices:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse",
                                                 "additionalContext": "\n".join(notices)}}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
