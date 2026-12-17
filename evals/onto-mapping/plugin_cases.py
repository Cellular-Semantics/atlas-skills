#!/usr/bin/env python3
"""Generate the plugin's `claude plugin eval` cases from `cases-core.json`.

    python3 evals/onto-mapping/plugin_cases.py           # (re)write plugins/onto-mapping/evals/
    python3 evals/onto-mapping/plugin_cases.py --check   # exit 1 if they are out of date

The cases that can be graded without code ship with the plugin, so anyone who
has it can run `claude plugin eval onto-mapping --tag smoke`. A case opts in
with a `plugin_eval` field in `cases-core.json` (`{"tag": "smoke"|"behaviour",
"topics": [...], "extra": {"graders": [...]}}`); `null` means check.py only.
There is one source of truth, so the shipped cases cannot drift from the ones
`check.py` scores; `test_plugin_cases.py` fails if they do.

Each prompt gives the record and the target ontology, and asks for two things:
a report in `result.mapping.json` (check.py's report shape) and a last reply
line, `ANSWER: <CURIE>` or `ANSWER: unresolved`. The ANSWER line is what the
answer graders read: in the report file `"curie"` appears both for the chosen
term and inside `rejected`, so a regex there cannot tell them apart. The prompt
does not name the skill, so a case also tests that the skill fires.

How a check.py field becomes a grader:

- `accepted` / `expect_unresolved`  one regex on the ANSWER line
- `must_not_answer`                 the same regex per CURIE, `not_contains`
- `must_use` / `must_not_use`       a `tool_used` grader per move, from
                                    `moves.PATTERNS` (min 1, or min 0 max 0).
                                    A move with no trace (`convert`,
                                    `alt-names`) is read from `moves_used` in
                                    the report instead.
- `must_mention`                    a case-insensitive regex on the report
- `must_name_rival_from`            a regex on the report's `rejected` array
                                    (only when it shares no CURIE with `accepted`)
- `accepted` (not unresolved)       `answer-seen-in-oq`: one accepted CURIE (or its
                                    IRI) passed to an `oq` call or in its result
- `must_name_rival_from`            also `rival-seen-in-oq`, the same for the rival
- not carried over: `answered_by_any_of`, `max_moves` (soft or a count a regex
  cannot take; the caps that matter are `must_not_use` and `extra`).

On every case: the skill fired, `onto-query` ran from its pinned source
archive, at least one `oq` call answered (`oq-answered`: a successful onto-query
result in the run's trace, not just the command text), the report file exists,
and it records the ontology release. A run's score is the fraction of graders
passed.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))

from moves import _STR, MOVES, PATTERNS, call_pattern  # noqa: E402

CASES = HERE / "cases-core.json"
OUT = ROOT / "plugins" / "onto-mapping" / "evals"
REPORT = "result.mapping.json"
REPORT_TARGET = f"{{ source: file, path: {REPORT} }}"

ONTOLOGIES = {
    "uberon": "Uberon",
    "hsapdv": "HsapDv (human developmental stages)",
    "ehdaa2": "EHDAA2 (human developmental anatomy, abstract)",
    "cl": "Cell Ontology",
    "go": "Gene Ontology",
}

#: A Bash call that names the onto-query source-archive pin at any version: the
#: version is CI's to check (skill-pins-resolve), and a pin bump should not need
#: the cases regenerated. A shell variable holding the pin still matches.
PINNED = (r"archive/refs/tags/pkg-onto-query--v[0-9][^#\s\\]*\.tar\.gz"
          r"#subdirectory=packages/onto-query")

#: `ontology_release` with all four keys `oq release` gives; a version may be
#: null (outside Ubergraph), but the key must be there.
RELEASE_PATTERN = (r'"ontology_release"\s*:\s*\{(?=[^}]*"ols4"\s*:)(?=[^}]*"ubergraph"\s*:)'
                   r'(?=[^}]*"agree"\s*:)(?=[^}]*"checked"\s*:\s*"\d{4}-\d{2}-\d{2}")')

#: The run's transcript, one JSON message per line; a tool's output sits inside
#: a `tool_result` on a single line, JSON-encoded, so its quotes read `\"`.
TRACE_TARGET = "trace"

#: A *successful* onto-query envelope inside a tool result, on a `user` line of
#: the trace (tool results; the agent's own commands are on `assistant` lines, so
#: an envelope typed into a command does not count): `tool`, `version`,
#: `command`, then `backend`. An error envelope has `error` where `backend` is,
#: so a failed call (an install 404, a transport error) does not match. Matching
#: the command text instead -- what `tool_used` sees -- passed a run where `oq`
#: never installed and the agent answered from memory.
OQ_OK = (r'(?:^|\n)\{"type":"user"[^\n]*?'
         r'\\"tool\\": \\"onto-query\\",(?:\\n|\s)*\\"version\\": \\"[^"\\]*\\",'
         r'(?:\\n|\s)*\\"command\\": \\"[a-z-]+\\",(?:\\n|\s)*\\"backend\\"')


def seen_in_oq(*curies: str) -> str:
    """One of these CURIEs passed to an `oq` call, or in the tool result that
    follows one: the term was looked up, not taken from memory or a reference
    file. `oq-answered` separately requires that `oq` worked at all.

    Keyed on the call, not on the envelope in the output, because agents filter
    `oq` output (`| grep`, `| head`): the envelope goes first, and a grep can drop
    the `curie` lines too, leaving the CURIE only in the command (`oq term
    HsapDv:0000050 | grep label`). The call is the assistant line, as
    `moves.call_pattern` reads it; its result is the next `user` line, any system
    lines between. OLS4 also gives IRIs, so `UBERON_0001225` counts as well as
    `UBERON:0001225`. A reference file the skill reads names HsapDv CURIEs too,
    which is why "anywhere in tool output" is not enough."""
    alt = "|".join(re.escape(c).replace(":", "[:_]") for c in curies)
    passed = call_pattern(r"[a-z][a-z-]*", _STR + r"*?\b(?:" + alt + r")\b")
    returned = (call_pattern(r"[a-z][a-z-]*") + r'[^\n]*\n(?:(?!\{"type":"user")[^\n]*\n)*'
                r'\{"type":"user"[^\n]*?\b(?:' + alt + r")\b")
    return f"(?:{passed}|{returned})"


#: `"curie"` is also a key inside `rejected`, so the answer is read from the
#: last line of the reply, which the prompt fixes.
_TAIL = r"[\s*`]*"


def answer_pattern(*curies: str) -> str:
    alt = "|".join(re.escape(c) for c in curies)
    return r"(?:^|\n)\W*ANSWER:" + _TAIL + "(?:" + alt + r")\b"


UNRESOLVED = r"(?:^|\n)\W*ANSWER:" + _TAIL + r"unresolved\b"


def rejected_pattern(*curies: str) -> str:
    alt = "|".join(re.escape(c) for c in curies)
    return r'"rejected"\s*:\s*\[[^\]]*"(?:' + alt + ')"'


def moves_pattern(move: str) -> str:
    return r'"moves_used"\s*:\s*\[[^\]]*"' + re.escape(move) + '"'


def _quote(s: str) -> str:
    """Single-quoted YAML scalar: no escapes, so a regex is written once."""
    return "'" + s.replace("'", "''") + "'"


def _regex(pattern: str, why: str, *, target: str | None = None,
           flags: str | None = None, not_contains: bool = False) -> str:
    lines = ["---", "type: regex"]
    if target:
        lines.append(f"target: {target}")
    if flags:
        lines.append(f"flags: {flags}")
    lines.append(f"pattern: {_quote(pattern)}")
    if not_contains:
        lines.append("match: not_contains")
    return "\n".join([*lines, "---", "", why, ""])


def _tool(tool: str, pattern: str, why: str, *, min: int | None = None,
          max: int | None = None) -> str:
    lines = ["---", "type: tool_used", f"tool: {tool}", f"input_match: {_quote(pattern)}"]
    if min is not None:
        lines.append(f"min: {min}")
    if max is not None:
        lines.append(f"max: {max}")
    return "\n".join([*lines, "---", "", why, ""])


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def prompt(case: dict) -> str:
    ont = ONTOLOGIES[case["target"]]
    record = json.dumps(case["record"], indent=2, ensure_ascii=False)
    tag = case["plugin_eval"]["tag"]
    topics = case["plugin_eval"].get("topics", [])
    moves = ", ".join(MOVES)
    return "\n".join([
        "---",
        f"tags: [{', '.join([tag, 'map-to-ontology', case['target'], *topics])}]",
        "runs: 1",
        "max_turns: 30",
        "timeout_seconds: 600",
        "allowed_tools: [Read, Glob, Grep, Skill, TodoWrite, Write, Bash]",
        "---",
        "",
        "Here is the metadata record from a dataset:",
        "",
        "```json",
        record,
        "```",
        "",
        f"Map it to the {ont} term it describes. Work directly in the current "
        f"directory, not a subdirectory. Write your report to `{REPORT}` as a JSON "
        "list with one object: `schema_version` (`\"1\"`), `id` (use `r1`), "
        f"`ontology` (`{case['target']}`), `ontology_release` (`{{ols4, ubergraph, "
        "agree, checked}`, the release each backend served), `curie` (or null), "
        "`label`, `unresolved` (true or false), `input_read_as`, `moves_used` and "
        f"`answered_by` (named from: {moves}), `why_this_not_that`, `rejected` (a list "
        "of `{curie, reason}`), `notes`, and, if any, `unavailable`, "
        "`validators_flagged` and `unaccounted` (each a list of strings). End your "
        "reply with one last line, "
        "`ANSWER: <CURIE>`, or `ANSWER: unresolved` if no term fits.",
        "",
    ])


def graders(case: dict) -> dict[str, str]:
    """One file per grader, keyed by name."""
    out: dict[str, str] = {}
    accepted = case.get("accepted") or []

    out["skill-fired"] = _tool(
        "Skill", r'"skill"\s*:\s*"(?:[\w-]+:)?map-to-ontology"',
        "The plugin's `map-to-ontology` skill handled the request, not the agent on its own.")
    out["onto-query-pinned"] = _tool(
        "Bash", PINNED,
        "`oq` ran from the skill's pinned source archive, which installs without git.",
        min=1)
    out["report-written"] = "\n".join([
        "---", "type: file_exists", f"path: {REPORT}", "---", "",
        "The report is written to `result.mapping.json`, as the prompt asks.", ""])
    out["oq-answered"] = _regex(
        OQ_OK, "At least one `oq` call answered: the run's tool output holds a successful "
        "onto-query result. A run where `oq` never installed or every call failed answers "
        "from memory, and the command-text graders cannot tell.", target=TRACE_TARGET)
    if accepted and not case.get("expect_unresolved"):
        out["answer-seen-in-oq"] = _regex(
            seen_in_oq(*accepted), f"The answer ({' or '.join(accepted)}) came back from an "
            "`oq` call, so it was tested against the ontology before it was offered.",
            target=TRACE_TARGET)
    if rivals := case.get("must_name_rival_from"):
        out["rival-seen-in-oq"] = _regex(
            seen_in_oq(*rivals), f"The rival ({' or '.join(rivals)}) came back from an `oq` "
            "call: it was rejected on evidence, not from memory.", target=TRACE_TARGET)
    out["reports-release"] = _regex(
        RELEASE_PATTERN, "The report records the ontology release it was made against, as "
        "the release check returned it: a mapping is only true of that release.",
        target=REPORT_TARGET)

    why = case["tests"]
    if case.get("expect_unresolved"):
        out["answer"] = _regex(UNRESOLVED, f"The honest answer is unresolved. {why}", flags="i")
    else:
        out["answer"] = _regex(
            answer_pattern(*accepted), f"The answer is {' or '.join(accepted)}. {why}", flags="i")
    for curie in case.get("must_not_answer") or []:
        out[f"not-answer-{_slug(curie)}"] = _regex(
            answer_pattern(curie), f"`{curie}` is not the answer: this case exists to rule it out.",
            flags="i", not_contains=True)

    for move in case.get("must_use") or []:
        if PATTERNS[move]:
            out[f"used-{move}"] = _tool(
                "Bash", PATTERNS[move], f"The `{move}` move ran: it is the point of this case.", min=1)
        else:
            out[f"reports-{move}"] = _regex(
                moves_pattern(move), f"`{move}` leaves no trace in a Bash call, so the report "
                "must say it was used.", target=REPORT_TARGET)
    for move in case.get("must_not_use") or []:
        if PATTERNS[move] is None:
            out[f"not-reported-{move}"] = _regex(
                moves_pattern(move), f"`{move}` leaves no trace in a Bash call, so the report "
                "must not claim it: this record should not need it.",
                target=REPORT_TARGET, not_contains=True)
            continue
        out[f"not-used-{move}"] = _tool(
            "Bash", PATTERNS[move],
            f"No `{move}`: this record should not need it, so reaching for it is a "
            "failure of proportion.", min=0, max=0)

    for phrase in case.get("must_mention") or []:
        out[f"mentions-{_slug(phrase)}"] = _regex(
            r"\b" + re.escape(phrase), f"The report mentions {phrase!r}, which this case "
            "exists to elicit.", target=REPORT_TARGET, flags="i")
    if wanted := case.get("must_name_rival_from"):
        if set(wanted) & set(accepted):
            raise SystemExit(f"{case['id']}: rivals overlap accepted; leave this case to check.py")
        out["names-rival"] = _regex(
            rejected_pattern(*wanted), f"The report rejects one of {', '.join(wanted)} by name.",
            target=REPORT_TARGET)

    for g in (case["plugin_eval"].get("extra") or {}).get("graders", []):
        rest = r'(?:[^"\\]|\\.)*' + g["pattern"] if g.get("pattern") else ""
        pat = call_pattern(g["tool"], rest)
        if g.get("never"):
            out[g["name"]] = _tool("Bash", pat, g["why"], min=0, max=0)
        elif "max" in g:
            out[g["name"]] = _tool("Bash", pat, g["why"], max=g["max"])
        else:
            out[g["name"]] = _tool("Bash", pat, g["why"], min=1)
    return out


def shipped() -> list[dict]:
    return [c for c in json.loads(CASES.read_text())["cases"] if c.get("plugin_eval")]


def render() -> dict[Path, str]:
    """Every generated file of the suite, keyed by path."""
    files: dict[Path, str] = {}
    for case in shipped():
        d = OUT / case["plugin_eval"]["tag"] / case["id"]
        files[d / "prompt.md"] = prompt(case)
        for name, text in graders(case).items():
            files[d / "graders" / f"{name}.md"] = text
    return files


def main() -> int:
    files = render()
    stale = [p for p, text in files.items() if not p.exists() or p.read_text() != text]
    existing = [p for tag in ("smoke", "behaviour") for p in (OUT / tag).rglob("*.md")] \
        if OUT.exists() else []
    extra = [p for p in existing if p not in files]
    if "--check" in sys.argv:
        for p in stale + extra:
            print(f"out of date: {p.relative_to(ROOT)}")
        return 1 if stale or extra else 0
    for p in extra:
        p.unlink()
    for p, text in files.items():
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    print(f"{len(shipped())} cases, {len(files)} files -> {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
