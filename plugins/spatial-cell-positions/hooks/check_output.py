#!/usr/bin/env python3
"""Validate a converted h5ad as soon as `cell-positions convert` writes it.

A conversion that runs to the end can still be wrong in ways the file does not
show: CCF axes swapped, mm left as mm, section coordinates in the CCF slot,
placeholder positions kept. ``cell-positions validate`` catches those (bounds,
painted fraction, the round trip against the source's parcellation index), and
this hook runs it straight after the convert, so a bad file is fixed before
anything is said from it.

Self-scoping: a Bash call whose command runs ``cell-positions convert`` and
whose output JSON names the h5ad it wrote. Anything else passes.

``CELL_POSITIONS_BIN`` points this at a local install instead of the pinned
release; ``CELL_POSITIONS_DATA`` is passed through as the data root.

Exit codes:
    0 -- not a convert, an output that validates, or a check that could not run
         (said as additionalContext)
    2 -- the output failed validation; Claude sees stderr
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

# One literal: the release tooling finds pins by pattern.
PACKAGE = "https://github.com/Cellular-Semantics/atlas-skills/archive/refs/tags/pkg-cell-positions--v0.3.0.tar.gz#subdirectory=packages/cell-positions"

CONVERT = re.compile(r"cell-positions\s+(?:\S+\s+)*?convert\b")
DATA_ROOT = re.compile(r"--data-root[=\s]+['\"]?([^\s'\"]+)")
#: A root set for the one command (`CELL_POSITIONS_DATA=/x cell-positions convert`).
ENV_ROOT = re.compile(r"(?:^|[\s;&])(?:export\s+)?CELL_POSITIONS_DATA=['\"]?([^\s'\";&]+)")


def converted_h5ad(data: dict) -> tuple[str, str | None] | None:
    tool_input = data.get("tool_input") or {}
    command = tool_input.get("command") if isinstance(tool_input, dict) else None
    if not isinstance(command, str) or not CONVERT.search(command):
        return None
    response = data.get("tool_response") or {}
    stdout = response.get("stdout") if isinstance(response, dict) else response
    if not isinstance(stdout, str):
        return None
    # The CLI prints one JSON object; take the last one in the output.
    start = stdout.rfind("\n{")
    try:
        result = json.loads(stdout[start + 1 if start >= 0 else 0:])
    except ValueError:
        return None
    if not isinstance(result, dict) or not result.get("ok") or not result.get("h5ad"):
        return None
    # Whatever root convert read from, validate must read the same references,
    # or the CCF and taxonomy checks come back unchecked and the guard is off.
    root = DATA_ROOT.search(command) or ENV_ROOT.search(command)
    return result["h5ad"], root.group(1) if root else None


def main() -> int:
    try:
        data = json.loads(sys.stdin.read())
    except (json.JSONDecodeError, OSError):
        return 0
    if not isinstance(data, dict):
        return 0
    found = converted_h5ad(data)
    if not found:
        return 0
    h5ad, root = found
    cwd = data.get("cwd") if isinstance(data.get("cwd"), str) and Path(data["cwd"]).is_dir() else None
    local = os.environ.get("CELL_POSITIONS_BIN", "").strip()
    base = [local] if local else ["uvx", "-q", "--from", PACKAGE, "cell-positions"]
    args = [*base, "validate", h5ad] + (["--data-root", root] if root else [])
    try:
        proc = subprocess.run(args, capture_output=True, text=True, timeout=600, cwd=cwd)
        report = json.loads(proc.stdout)
    except (OSError, subprocess.TimeoutExpired, ValueError) as exc:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse",
                                                 "additionalContext": f"cell-positions validate could not run on {h5ad} ({exc}); it is unchecked"}}))
        return 0
    bad = [c for c in report.get("checks", []) if c.get("status") == "fail"]
    unchecked = [c for c in report.get("checks", []) if c.get("status") == "unchecked"]
    if bad:
        lines = "\n".join(f"  - {c['id']}: {c['message']}" for c in bad)
        sys.stderr.write(f"{Path(h5ad).name} was written but fails validation:\n{lines}\n"
                         "Fix the spec (axis order, units, coordinate space, missing_value, accession route) "
                         "and convert again. Do not report this output.\n")
        return 2
    if unchecked:
        text = "; ".join(f"{c['id']}: {c['message']}" for c in unchecked)
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse",
                                                 "additionalContext": f"{h5ad} validated with unchecked checks: {text}"}}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
