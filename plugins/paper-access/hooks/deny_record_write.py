#!/usr/bin/env python3
"""Deny any direct write to a paper availability record.

An `availability.json` carries identifiers and publication metadata, and every
value in it is either something the caller supplied or something an API
returned. An agent editing the file is, by construction, writing a value with
neither provenance — a recalled DOI or a remembered title. That is the one
failure mode the record exists to make impossible, and it is invisible
afterwards, so it is denied at the point of the write rather than validated
after it.

The one field a person or an agent may set is `notes`, which has its own
command (`paper-access note`) and cannot be mistaken for an identifier.

PreToolUse on Write, Edit, MultiEdit, NotebookEdit and Bash. For Bash it reads
the command for the plain ways a shell writes a file: a redirection, ``tee``,
``sed -i``, ``cp``/``mv``/``install``/``dd``/``truncate``. It does not run or
interpret code, so ``python -c "open('availability.json','w')..."`` or a script
that writes the file is not seen. That is a stated limit, not a guarantee:
SKILL.md says the same, and ``paper-access check`` (and ``show``) validates any
record that was edited anyway. Pure stdlib and no subprocess: this runs on every
write and every shell command in the session, so it has to be cheap.

Exit codes:
    0 — not a record; allow
    2 — a record; deny, and Claude sees stderr
"""

from __future__ import annotations

import json
import shlex
import sys
from pathlib import Path

RECORD_NAME = "availability.json"

MESSAGE = f"""\
{RECORD_NAME} is written by the paper-access CLI and by nothing else.

Every identifier and every metadata value in it carries the provenance of where
it came from — the caller, or a named API at a recorded time. A hand-written
value has neither, and nothing downstream can tell it apart from a real one.

What you probably want instead:

  paper-access fetch  --store <store> --id <id>    walk the waterfall
  paper-access adopt  --store <store> --id <id> --file <path>
                                                   take in a supplied file
  paper-access note   --store <store> --id <id> --text "..."
                                                   the one free-text field
  paper-access show   --store <store> --id <id>    read the record

If the record is wrong, the fix is a CLI command or a bug in the CLI, never an
edit here."""


SEPARATORS = {"|", "||", "&&", ";", "&", "|&"}
COPIERS = {"cp", "mv", "install", "ln", "rsync", "truncate"}
ASSIGNMENT = "="


def _is_record(word: str) -> bool:
    return Path(word).name == RECORD_NAME


def _redirects_to_record(tokens: list[str]) -> bool:
    for i, token in enumerate(tokens[:-1]):
        # ">", ">>", ">|", "&>", and a numbered one like "2>" (which shlex
        # splits as "2" then ">"): all of them end in a run of '>' characters.
        if (
            token
            and set(token) <= {">", "|", "&"}
            and ">" in token
            and _is_record(tokens[i + 1])
        ):
            return True
    return False


def _segment_writes_record(words: list[str]) -> bool:
    # Skip leading VAR=value words and a sudo/command/env prefix.
    i = 0
    while i < len(words) and (
        (ASSIGNMENT in words[i] and not words[i].startswith("-"))
        or Path(words[i]).name in {"sudo", "command", "env", "nohup", "time"}
    ):
        i += 1
    if i >= len(words):
        return False
    program = Path(words[i]).name
    args = words[i + 1:]
    named = [a for a in args if _is_record(a)]
    if program == "tee":
        return bool(named)
    if program in {"sed", "perl"}:
        in_place = any(a.startswith("-i") or a == "--in-place" for a in args) or (
            program == "perl" and any(a.startswith("-p") and "i" in a[1:] for a in args)
        )
        return in_place and bool(named)
    if program in COPIERS:
        # Only the destination is written: the last operand, or -t DIR's file.
        operands = [a for a in args if not a.startswith("-")]
        return bool(operands) and _is_record(operands[-1])
    if program == "dd":
        return any(a.startswith("of=") and _is_record(a[3:]) for a in args)
    return False


def bash_writes_record(command: str) -> bool:
    """Whether a shell command plainly writes to an availability.json."""
    try:
        lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        tokens = list(lexer)
    except ValueError:
        return False
    if _redirects_to_record(tokens):
        return True
    segment: list[str] = []
    for token in [*tokens, ";"]:
        if token in SEPARATORS:
            if _segment_writes_record(segment):
                return True
            segment = []
        else:
            segment.append(token)
    return False


def main() -> int:
    try:
        hook_input = json.loads(sys.stdin.read())
    except (json.JSONDecodeError, OSError):
        return 0

    tool_input = hook_input.get("tool_input") or {}
    if not isinstance(tool_input, dict):
        return 0
    file_path = tool_input.get("file_path") or tool_input.get("path") or ""
    command = tool_input.get("command")
    if file_path:
        if Path(file_path).name != RECORD_NAME:
            return 0
    elif isinstance(command, str) and command:
        if not bash_writes_record(command):
            return 0
    else:
        return 0

    print(MESSAGE, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
