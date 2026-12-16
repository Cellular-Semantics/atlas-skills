"""The named moves a mapping report can say it used.

These are the section headings under Stage 2 (Find) in the skill, plus the
quantity route from Stage 1. They are a closed vocabulary on purpose: a report
that names a move not in this list, or a case that asks for one, is a typo or a
drift between the skill text and the eval, and either is worth failing on
rather than silently ignoring.

Keep in step with `plugins/onto-mapping/skills/map-to-ontology/SKILL.md`.
"""

from __future__ import annotations

MOVES = {
    "convert": "Stage 1: convert, construct, verify -- the route for a quantity",
    "exact": "the exact probe",
    "stemmed": "the stemmed probe",
    "alt-names": "names the ontology might actually use (word substitution)",
    "region": "search inside a region (cohort --under)",
    "common-ancestors": "common ancestors of a seed set",
    "relations": "parts and inhabitants of a structure",
    "outside-ubergraph": "neighbours, hierarchy, crosswalk, xrefs",
}

#: How each move shows in a session's Bash calls, for `claude plugin eval`'s
#: `tool_used` graders, which cannot run code. Each value is the regex for one
#: move, matched against the JSON-encoded tool input; `None` means the move
#: leaves no distinct trace, so a case can only check what the report says.
#:
#: The skill calls `$OQ <cmd>`, `"$OQ" <cmd>` or a wrapper, so a pattern keys on
#: the subcommand word after an `oq`/`OQ` token (also at the start of a line, where
#: the JSON has `\n` before it), inside the `command` string
#: (a `description` that mentions it is not a call), and skips `--help`.
#: `run-batch.py` records the bug from matching a literal lowercase `oq `.
_STR = r'(?:[^"\\]|\\.)'
_CALL = r'"command"\s*:\s*"' + _STR + r'*?(?:\b|(?<=\\[nt]))(?:oq|OQ(?:_BIN)?)[}\\"\x27]*\s+'


def call_pattern(subcommand: str, rest: str = "") -> str:
    """The regex for a call to one `oq` subcommand, e.g. `term` or `lexical`."""
    return _CALL + subcommand + r"\b(?!" + _STR + r"*--help)" + rest


PATTERNS: dict[str, str | None] = {
    # `lexical` runs exact,stemmed unless told otherwise, so exact is out only
    # when --probes names probes that leave it out ...
    "exact": call_pattern("lexical", r"(?!" + _STR + r'*--probes[ =]+(?![^\s"\\]*exact))'),
    # ... and stemmed runs by default (no --probes) or when named in it.
    "stemmed": call_pattern(
        "lexical",
        r"(?:(?!" + _STR + r"*--probes)|" + _STR + r'*--probes[ =]+[^\s"\\]*stemmed)',
    ),
    "region": call_pattern("cohort", _STR + r"*--under\b"),
    "common-ancestors": call_pattern("common-ancestors"),
    "relations": call_pattern("relations"),
    "outside-ubergraph": call_pattern(r"(?:neighbours|hierarchy|crosswalk|xrefs)"),
    "convert": None,
    "alt-names": None,
}


def unknown(names) -> list[str]:
    return sorted({n for n in names or [] if n not in MOVES})


def describe() -> str:
    return "\n".join(f"  {k:<18} {v}" for k, v in MOVES.items())
