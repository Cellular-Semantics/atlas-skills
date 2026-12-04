#!/usr/bin/env python3
"""Check a .colocation-evidence.json straight after it is written.

An evidence record says a literature claim is supported, contradicted or not
testable, and cites the numbers. The errors in one read perfectly well: a
label that is the paper's wording or a sibling type's name, an accession typed
from memory, a number rounded the convenient way, a category that is not the
row's, a verdict that says more than the categories do. This runs
``cell-positions check-evidence`` on the file, which checks every record
against the scores or region-profile file it names, and sends any problem back
to the model before anything is said from the record.

It cannot check that the relation is the one the sentence asserts, or that
the atlas types are the ones the authors meant.

Self-scoping: a Write/Edit/MultiEdit of a file ending ``.colocation-evidence.json``,
or a Bash command that writes one. ``CELL_POSITIONS_BIN`` points this at a
local install instead of the pinned release.

Exit codes:
    0 -- not an evidence file, a file that passes, or a check that could not
         run (said as additionalContext)
    2 -- a file with problems; Claude sees stderr
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

# One literal: the release tooling finds pins by pattern.
PACKAGE = "https://github.com/Cellular-Semantics/atlas-skills/archive/refs/tags/pkg-cell-positions--v0.2.0.tar.gz#subdirectory=packages/cell-positions"

SUFFIX = ".colocation-evidence.json"
BASH_PATH = re.compile(r"""[^\s'"<>|;&()=]+\.colocation-evidence\.json""")
BASH_WRITES = re.compile(r">|\btee\b|\bsed\s+(?:\S+\s+)*-i|\b(?:cp|mv)\b|json\.dump\(|\.write_text\(|open\([^)]*['\"][wax+]")


def evidence_paths(data: dict) -> list[Path]:
    tool_input = data.get("tool_input") or {}
    if not isinstance(tool_input, dict):
        return []
    cwd = data.get("cwd") if isinstance(data.get("cwd"), str) else None
    command = tool_input.get("command")
    if isinstance(command, str):
        names = BASH_PATH.findall(command) if BASH_WRITES.search(command) and "cell-positions" not in command else []
    else:
        fp = tool_input.get("file_path") or ""
        names = [fp] if isinstance(fp, str) and fp.endswith(SUFFIX) else []
    out = []
    for n in dict.fromkeys(names):
        p = Path(n)
        if not p.is_absolute() and cwd:
            p = Path(cwd) / p
        if p.is_file():
            out.append(p)
    return out


def main() -> int:
    try:
        data = json.loads(sys.stdin.read())
    except (json.JSONDecodeError, OSError):
        return 0
    if not isinstance(data, dict):
        return 0
    paths = evidence_paths(data)
    if not paths:
        return 0
    local = os.environ.get("CELL_POSITIONS_BIN", "").strip()
    base = [local] if local else ["uvx", "-q", "--from", PACKAGE, "cell-positions"]
    cwd = data.get("cwd") if isinstance(data.get("cwd"), str) and Path(data["cwd"]).is_dir() else None
    problems, notices = [], []
    for p in paths:
        try:
            proc = subprocess.run([*base, "check-evidence", str(p)], capture_output=True, text=True,
                                  timeout=120, cwd=cwd)
            result = json.loads(proc.stdout)
        except (OSError, subprocess.TimeoutExpired, ValueError) as exc:
            notices.append(f"cell-positions check-evidence could not run ({exc}); {p} is unchecked")
            continue
        if proc.returncode == 2:
            problems.append(f"{p}:\n" + "\n".join(f"  - {x}" for x in result.get("problems", [])))
    if problems:
        sys.stderr.write("The evidence record does not match the results it cites. Copy accessions, labels, "
                         "categories and numbers from the results file, and take the verdict from the relation "
                         "table (cell-positions relations). Do not report it until it passes:\n"
                         + "\n".join(problems) + "\n")
        return 2
    if notices:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse",
                                                 "additionalContext": "\n".join(notices)}}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
