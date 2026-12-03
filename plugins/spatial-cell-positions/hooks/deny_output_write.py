#!/usr/bin/env python3
"""Deny direct writes to the files only `cell-positions convert` may write.

A converted h5ad and the dataset manifest beside a spec carry numbers the CLI
computed (counts, checksums, coverage) and coordinates it transformed under a
recorded spec. A hand edit breaks that link invisibly: the file still loads and
validates as a shape, but no longer says what was done to the data.

Protected:
- ``*.h5ad`` in a directory named ``converted`` (the CLI's default output);
- ``manifest.json`` in a directory that also holds a ``spec.json``.

PreToolUse on Write, Edit, MultiEdit, NotebookEdit and Bash. For Bash it denies
a command that writes *to* a protected path: as a redirection target, a ``tee``
or ``sed -i`` operand, a ``cp``/``mv`` destination, or the path given to
``write_h5ad``, ``open(..., 'w')`` or ``.write_text`` in inline code, unless
that segment is a ``cell-positions`` call. Reading one is never denied. It does not run or interpret
code, so a script file that writes the h5ad is not seen; ``cell-positions
validate`` still checks whatever was written. Standard library only, no
subprocess: this runs on every write and shell command in the session.

Exit codes:
    0 -- not protected; allow
    2 -- protected; deny, and Claude sees stderr
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

MESSAGE = """\
{path} is written by `cell-positions convert` and nothing else.

The h5ad and the dataset manifest record what the conversion did under a spec:
counts, source checksums, coverage, and the transformed coordinates. To change
them, change datasets/<id>/spec.json and run:

  cell-positions check-spec datasets/<id>/spec.json --columns
  cell-positions convert datasets/<id>/spec.json
  cell-positions validate <data-root>/converted/<id>.h5ad

If the output is wrong, the fix is in the spec or the CLI, never an edit here."""

PATH = re.compile(r"""[^\s'"<>|;&()=]+(?:\.h5ad|manifest\.json)""")
#: Each of these names the path it writes; only that path is judged, so a read
#: of a protected file with output sent elsewhere (``> /tmp/x``, ``2>&1``) passes.
TARGETED = [
    re.compile(r""">{1,2}\|?\s*['"]?([^\s'"<>|;&()]+)"""),                   # shell redirection
    re.compile(r"""\bwrite_h5ad\(\s*r?['"]([^'"]+)['"]"""),                   # anndata
    re.compile(r"""\bopen\(\s*r?['"]([^'"]+)['"]\s*,\s*r?['"][^'"]*[wax+]"""),  # open(path, 'w')
    re.compile(r"""['"]([^'"]+)['"]\s*\)\s*\.write_(?:text|bytes)\("""),       # Path(path).write_text
]
#: Commands whose path operands are all written to.
IN_PLACE = re.compile(r"(?:^|\s)(?:tee|truncate)\b|\bsed\s+(?:\S+\s+)*-i|\bperl\s+-\S*i")
#: Copies write only their last operand: copying a manifest *out* is a read.
COPIERS = {"cp", "mv", "install", "rsync"}
SEGMENTS = re.compile(r"\s*(?:&&|\|\||;|\|(?!&))\s*")


def protected(path: Path, cwd: str | None) -> bool:
    p = path if path.is_absolute() or not cwd else Path(cwd) / path
    if p.suffix == ".h5ad" and p.parent.name == "converted":
        return True
    return p.name == "manifest.json" and (p.parent / "spec.json").exists()


def bash_hits(command: str, cwd: str | None) -> list[str]:
    hits = []
    for segment in SEGMENTS.split(command):
        words = segment.split()
        if not words or any(Path(w).name == "cell-positions" for w in words):
            continue  # the CLI is the one writer allowed
        if Path(words[0]).name in COPIERS:
            operands = [w for w in words[1:] if not w.startswith("-")]
            if operands and protected(Path(operands[-1]), cwd):
                hits.append(operands[-1])
            continue
        if IN_PLACE.search(segment):
            hits += [m for m in PATH.findall(segment) if protected(Path(m), cwd)]
        for pattern in TARGETED:
            hits += [t for t in pattern.findall(segment) if protected(Path(t), cwd)]
    return hits


def main() -> int:
    try:
        data = json.loads(sys.stdin.read())
    except (json.JSONDecodeError, OSError):
        return 0
    if not isinstance(data, dict):
        return 0
    tool_input = data.get("tool_input") or {}
    if not isinstance(tool_input, dict):
        return 0
    cwd = data.get("cwd") if isinstance(data.get("cwd"), str) else None
    command = tool_input.get("command")
    if isinstance(command, str):
        hits = bash_hits(command, cwd)
    else:
        target = tool_input.get("file_path") or tool_input.get("notebook_path") or tool_input.get("path") or ""
        hits = [target] if isinstance(target, str) and target and protected(Path(target), cwd) else []
    if hits:
        sys.stderr.write(MESSAGE.format(path=hits[0]) + "\n")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
