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
``sed -i``, ``cp``/``mv``/``install``/``rsync`` (into a directory too, looking
for a record in what is copied), ``dd``, ``ln``, ``truncate``, and the same
inside ``find -exec``, ``xargs`` and ``sh -c``. It does not run or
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

import glob
import json
import os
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
#: Commands that put files somewhere. ``ln`` and ``truncate`` name the file they
#: write; the others copy or move something *into* a destination.
COPIERS = {"cp", "mv", "install", "rsync"}
PREFIXES = {"sudo", "command", "env", "nohup", "time", "nice"}
SHELLS = {"bash", "sh", "zsh", "dash", "ksh"}
#: xargs options that take a value, so the value is not mistaken for the command.
XARGS_VALUED = {"-I", "-i", "-n", "-P", "-L", "-d", "-E", "-s", "-a", "--max-args",
                "--max-procs", "--max-lines", "--delimiter", "--arg-file"}
ASSIGNMENT = "="
#: How many entries to look at in a source tree, so a huge one cannot stall the hook.
WALK_LIMIT = 5000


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


def _resolve(word: str, cwd: str | None) -> Path:
    path = Path(word).expanduser()
    return path if path.is_absolute() or not cwd else Path(cwd) / path


def _tree_holds_record(root: Path) -> bool:
    """Whether a directory (or a glob's matches) has an availability.json in it."""
    seen = 0
    try:
        for _, _, files in os.walk(root):
            if RECORD_NAME in files:
                return True
            seen += len(files)
            if seen > WALK_LIMIT:
                return False
    except OSError:
        return False
    return False


def _expand(word: str, cwd: str | None) -> list[Path]:
    """A source operand as paths: itself, or what its glob matches."""
    path = _resolve(word, cwd)
    if any(ch in word for ch in "*?["):
        return [Path(m) for m in glob.glob(str(path))]
    return [path]


def _copy_writes_record(program: str, args: list[str], cwd: str | None) -> bool:
    """Whether a cp, mv, install or rsync puts an availability.json in place.

    The destination is written. It is a record when it is named as one, or when
    it is a directory and something copied into it is one: a source named
    ``availability.json``, or (for a recursive copy, a sync or a move) a source
    directory with one inside. Copying a record *out*, to a file with another
    name, is a read.
    """
    target: str | None = None
    operands: list[str] = []
    recursive = program in {"rsync", "mv"}
    i = 0
    while i < len(args):
        word = args[i]
        if word in ("-t", "--target-directory") and i + 1 < len(args):
            target = args[i + 1]
            i += 2
            continue
        if word.startswith("--target-directory="):
            target = word.split("=", 1)[1]
        elif word.startswith("--"):
            recursive = recursive or word in ("--recursive", "--archive")
        elif word.startswith("-") and word != "-":
            recursive = recursive or any(c in word[1:] for c in "rRa")
        else:
            operands.append(word)
        i += 1
    if target is None:
        if len(operands) < 2:
            return False
        *sources, dest = operands
        if _is_record(dest):
            return True
        into_a_directory = dest.endswith("/") or _resolve(dest, cwd).is_dir() or len(sources) > 1
    else:
        sources, dest = operands, target
        into_a_directory = True
    if not into_a_directory:
        return False
    for source in sources:
        if _is_record(source):
            return True
        if recursive:
            for path in _expand(source, cwd):
                if path.is_dir() and _tree_holds_record(path):
                    return True
    return False


def _segment_writes_record(words: list[str], cwd: str | None = None) -> bool:
    # Skip leading VAR=value words and a sudo/command/env/nice prefix.
    i = 0
    while i < len(words) and (
        (ASSIGNMENT in words[i] and not words[i].startswith("-"))
        or Path(words[i]).name in PREFIXES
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
        return _copy_writes_record(program, args, cwd)
    if program in {"ln", "truncate"}:
        operands = [a for a in args if not a.startswith("-")]
        return bool(operands) and (
            _is_record(operands[-1]) if program == "ln" else any(map(_is_record, operands))
        )
    if program == "dd":
        return any(a.startswith("of=") and _is_record(a[3:]) for a in args)
    if program == "xargs":
        # The command is the first word that is not an option or an option's value.
        j = 0
        while j < len(args) and args[j].startswith("-"):
            j += 2 if args[j] in XARGS_VALUED else 1
        return _segment_writes_record(args[j:], cwd)
    if program == "find":
        if any(args[k] in ("-fprint", "-fprint0", "-fprintf", "-fls") and _is_record(args[k + 1])
               for k in range(len(args) - 1)):
            return True
        # A `\;` ends the -exec's command and was already split off as a separator.
        for k, word in enumerate(args):
            if word in ("-exec", "-execdir", "-ok", "-okdir"):
                inner = [w for w in args[k + 1:] if w != "+"]
                return _segment_writes_record(inner, cwd)
        return False
    if program in SHELLS and "-c" in args:
        k = args.index("-c")
        return k + 1 < len(args) and bash_writes_record(args[k + 1], cwd)
    return False


def bash_writes_record(command: str, cwd: str | None = None) -> bool:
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
            if _segment_writes_record(segment, cwd):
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
        cwd = hook_input.get("cwd")
        if not bash_writes_record(command, cwd if isinstance(cwd, str) and cwd else None):
            return 0
    else:
        return 0

    print(MESSAGE, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
