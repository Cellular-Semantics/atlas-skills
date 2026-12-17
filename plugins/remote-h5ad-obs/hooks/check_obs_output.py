#!/usr/bin/env python3
"""Check an obs table or a profile straight after it is written.

The obs table's floor is that the cell ids survive, as `cell_id`, unique and
never null. `h5ad-obs` keeps it, but the table rarely stays as it was written:
a subset saved with `to_csv(index=False)`, a `reset_index()` that renames the
ids `index`, a concatenation that repeats them. Each reads perfectly well, and
nothing built on it can be joined back to cells. A profile saved as JSON and
then edited can stop adding up the same way. This runs `h5ad-obs --check` on
the file and sends the problems back to the model by code, so the file is fixed
before anything is said from it.

It does not stop the write: a PostToolUse hook runs after the file is on disk,
and it checks exactly what was written. Exit 2 sends stderr back to the model.

Self-scoping. It acts on:
- the output of an `h5ad-obs` read in a Bash command: `--out PATH`, or the
  default `obs.<format>` when there is no `--out`;
- a profile redirected from `h5ad-obs ... --profile [json]` (`> PATH.json`);
- any `.parquet`, `.csv` or `.tsv` whose name has `obs` as a word in it
  (`obs.parquet`, `tasic_obs.tsv`, `obs_subset.csv`), when a Write, Edit or
  MultiEdit writes it or a Bash command names it;
- any `.json` written or named the same way whose content is a profile (it
  carries `profile_format`).
Anything else is left alone: a CSV of gene counts is not an obs table. A name the
shell builds (`"$OUT"`) is not resolved; such a file is covered only by the
skill's own `h5ad-obs --check` step. `h5ad-obs --check` commands themselves are
skipped, since their verdict is already in front of the model.

The checking is `h5ad-obs --check`, in the package, where it is unit-tested.
This is a shim. `H5AD_OBS_BIN` points it at a local install instead of the
pinned release, for iterating on the checker.

Exit codes:
    0 -- nothing to check, files that pass, or a check that could not run. Exit-0
         stderr never reaches the model, so "unchecked" is also sent as
         `additionalContext` on stdout, which does.
    2 -- a file that fails; it is written, and Claude sees stderr. A checker's
         non-zero exit counts only when its stdout is the check's own JSON with
         `ok: false`: uvx and argparse fail with non-zero codes too.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

# One literal, not two concatenated: the release tooling finds pins by pattern.
PACKAGE = "h5ad-obs[parquet] @ https://github.com/Cellular-Semantics/atlas-skills/archive/refs/tags/pkg-h5ad-obs--v0.5.1.tar.gz#subdirectory=packages/h5ad-obs"

TABLE = (".parquet", ".csv", ".tsv")
OBS_NAME = re.compile(r"(?i)(?:^|[_.\-])obs(?:$|[_.\-])")
PATHISH = re.compile(r"""[^\s'"<>|;&()=]+\.(?:parquet|csv|tsv|json)\b""")


def _words(command: str) -> list[str]:
    try:
        return shlex.split(command, comments=False, posix=True)
    except ValueError:
        return command.split()


def _segments(command: str) -> list[str]:
    """The command split at `;`, `&&`, `||` and `|`, so one call's flags are not
    read as another's."""
    return [s for s in re.split(r"\|\||&&|[;|\n]", command) if s.strip()]


def h5ad_obs_outputs(command: str) -> list[str]:
    """Files an `h5ad-obs` call in this command writes."""
    out: list[str] = []
    for seg in _segments(command):
        words = _words(seg)
        if not any(w == "h5ad-obs" or w.endswith("/h5ad-obs") for w in words):
            continue
        if {"--check", "--schema", "--list-columns", "--help", "--version"} & set(words):
            continue
        if "--profile" in words or any(w.startswith("--profile=") for w in words):
            m = re.search(r">\s*([^\s;&|]+\.json)\b", seg)
            if m:
                out.append(m.group(1).strip("'\""))
            continue
        target, fmt = None, "parquet"
        for i, w in enumerate(words):
            if w == "--out" and i + 1 < len(words):
                target = words[i + 1]
            elif w.startswith("--out="):
                target = w.split("=", 1)[1]
            elif w == "--format" and i + 1 < len(words):
                fmt = words[i + 1]
            elif w.startswith("--format="):
                fmt = w.split("=", 1)[1]
        out.append(target or f"obs.{fmt}")
    return out


def named_paths(hook_input: dict) -> tuple[list[str], set[str]]:
    """(candidate paths, the ones an `h5ad-obs` call wrote)."""
    tool_input = hook_input.get("tool_input") or {}
    if not isinstance(tool_input, dict):
        return [], set()
    command = tool_input.get("command")
    if isinstance(command, str):
        if re.search(r"h5ad-obs\b[^;&|\n]*--check", command):
            return [], set()
        from_cli = h5ad_obs_outputs(command)
        found = list(from_cli)
        for p in PATHISH.findall(command):
            if OBS_NAME.search(Path(p).stem) or p.endswith(".json"):
                found.append(p)
        return list(dict.fromkeys(found)), set(from_cli)
    file_path = tool_input.get("file_path") or tool_input.get("path") or ""
    return ([file_path] if isinstance(file_path, str) and file_path else []), set()


def in_scope(path: Path, from_h5ad_obs: bool) -> bool:
    if path.suffix.lower() in TABLE:
        return from_h5ad_obs or bool(OBS_NAME.search(path.stem))
    if path.suffix.lower() == ".json":
        try:
            body = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError):
            return False
        except json.JSONDecodeError:
            # Broken JSON is a profile only if it was meant as one.
            return from_h5ad_obs
        return isinstance(body, dict) and "profile_format" in body
    return False


def is_verdict(stdout: str) -> bool:
    try:
        report = json.loads(stdout)
    except ValueError:
        return False
    return (isinstance(report, dict) and report.get("ok") is False
            and isinstance(report.get("problems"), list) and bool(report["problems"]))


def check(path: Path) -> tuple[int, str, str]:
    """(exit code, problems for the model, unchecked notice) for one file."""
    local = os.environ.get("H5AD_OBS_BIN", "").strip()
    command = [local] if local else ["uvx", "-q", "--from", PACKAGE, "h5ad-obs"]
    try:
        proc = subprocess.run([*command, str(path), "--check"],
                              capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired) as exc:
        # A checker that cannot run must not look like a checker that passed.
        return 0, "", f"h5ad-obs --check could not run ({exc}); {path} is unchecked"
    if proc.returncode == 0:
        return 0, "", ""
    if not is_verdict(proc.stdout):
        # Not a verdict on the file: the checker itself failed (no network, the
        # pinned tag not published yet, an install without --check).
        return 0, "", (f"h5ad-obs --check failed (exit {proc.returncode}); {path} is "
                       f"unchecked\n{proc.stderr}")
    lines = "".join(f"{path}: {p['code']}: {p['message']}\n"
                    for p in json.loads(proc.stdout)["problems"])
    return 2, lines, ""


def main() -> int:
    try:
        hook_input = json.loads(sys.stdin.read())
    except (json.JSONDecodeError, OSError):
        return 0
    if not isinstance(hook_input, dict):
        return 0

    cwd = hook_input.get("cwd")
    cwd = Path(cwd) if isinstance(cwd, str) and cwd else None
    paths, from_cli = named_paths(hook_input)

    targets: list[Path] = []
    for raw in paths:
        path = Path(raw).expanduser()
        if not path.is_absolute() and cwd is not None:
            path = cwd / path
        if path.is_file() and in_scope(path, raw in from_cli) and path not in targets:
            targets.append(path)

    code, problems, notices = 0, [], []
    for path in targets:
        rc, bad, unchecked = check(path)
        code = max(code, rc)
        if bad:
            problems.append(bad)
        if unchecked:
            notices.append(unchecked)

    if code == 2:
        sys.stderr.write("".join(problems))
        sys.stderr.write(
            "Fix the file before reporting from it. An obs table keeps the cell ids as "
            "`cell_id`, unique and never null: keep the index when writing (pandas "
            "`index=True`, the default), and do not `reset_index(drop=True)`. A profile "
            "comes from `h5ad-obs --profile json`, not from editing one.\n")
        return 2
    if notices:
        text = "\n".join(n.rstrip("\n") for n in notices)
        sys.stderr.write(text + "\n")
        # Exit-0 stderr is not shown to the model; additionalContext is.
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PostToolUse", "additionalContext": text}}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
