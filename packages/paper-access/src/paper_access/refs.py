"""Check the identifiers in a written document against a store.

A DOI quoted in a report is an assertion about which paper a claim came from.
A recalled one is wrong in a way no reader can detect, and a reader who tries
to follow it lands on a different paper or on nothing. So before a document
goes anywhere, every identifier in it should be one the store actually holds.

Deliberately one-directional: it complains about identifiers the store does not
know, never about papers the document does not cite. A report that covers a
subset of a corpus is the normal case.

An identifier the store holds only as a search candidate, which nobody has
confirmed, is flagged too, unless the sentence that cites it is plainly asking
about it ("may be PMID: n; please confirm"). Stating a candidate as the paper is
the same claim as recalling an identifier, just with a search behind it (#78).
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .errors import PaperAccessError
from .ids import find_id_spans
from .store import read_all

#: Words that make a sentence a question about an identifier, wherever they
#: are in it. ``confirm`` but not ``confirmed``: "the confirmed PMID" is a claim.
HEDGES = re.compile(
    r"\b(?:candidates?|unconfirmed|not\s+(?:yet\s+)?confirmed|confirm|"
    r"awaiting\s+confirmation|unverified|tentative(?:ly)?)\b",
    re.IGNORECASE,
)

#: A modal hedge counts only right before the identifier ("may be PMID: n",
#: "possibly doi:..."). Anywhere else in a sentence it is usually about the
#: science: "X may regulate Y (PMID: n)" still states which paper said so.
_MODAL_BEFORE = re.compile(
    r"\b(?:may|might|could|possibly|perhaps|probably|likely)(?:\s+be)?(?:\s+the)?"
    r"(?:\s+(?:paper|article|record|one))?\s*[:,(]?\s*(?:at\s+)?$",
    re.IGNORECASE,
)

#: Where a sentence ends: . ! or ? before whitespace, or a line break. A DOI's
#: own full stops have no space after them, so they do not end anything.
_SENTENCE_END = re.compile(r"[.!?](?=\s)|\n")


def held_ids(store_root: str | Path) -> tuple[dict[str, set[str]], dict[str, dict[str, str]]]:
    """What the store holds, by kind: confirmed values, and candidate-only ones.

    A value counts as confirmed if any record holds it confirmed. The second
    map holds the rest, each with the input it is a candidate for, so a finding
    can say which question it belongs to.
    """
    confirmed: dict[str, set[str]] = {"doi": set(), "pmid": set(), "pmcid": set()}
    candidates: dict[str, dict[str, str]] = {"doi": {}, "pmid": {}, "pmcid": {}}
    for record in read_all(store_root):
        for kind, identifier in record.ids.items():
            if identifier.confirmed:
                confirmed.setdefault(kind, set()).add(identifier.value)
            else:
                candidates.setdefault(kind, {}).setdefault(identifier.value, record.input)
    for kind, values in confirmed.items():
        for value in values:
            candidates.get(kind, {}).pop(value, None)
    return confirmed, candidates


def sentence_around(text: str, start: int, end: int) -> str:
    """The sentence a mention sits in, its closing punctuation included."""
    begin = 0
    for match in _SENTENCE_END.finditer(text, 0, start):
        begin = match.end()
    after = _SENTENCE_END.search(text, end)
    finish = after.end() if after else len(text)
    return text[begin:finish]


def hedged(text: str, start: int, end: int) -> bool:
    """Whether the sentence around a mention asks about it rather than asserting it.

    A question, or a word about confirmation, anywhere in the sentence; or a
    modal word ("may be", "possibly") right before the identifier.
    """
    sentence = sentence_around(text, start, end)
    if sentence.rstrip().endswith("?") or HEDGES.search(sentence):
        return True
    before = text[max(0, start - 40) : start]
    return bool(_MODAL_BEFORE.search(before))


def check_document(document: str | Path, store_root: str | Path) -> list[dict[str, Any]]:
    """Identifiers in a document that the store does not vouch for.

    Returns:
        One entry per identifier, with its ``kind``, ``value`` and ``problem``:
        ``not_in_store``, or ``unconfirmed`` for a candidate stated as fact
        (which also carries ``candidate_for``, the input it was proposed for).
        Empty when everything checks out.
    """
    path = Path(document)
    if not path.is_file():
        raise PaperAccessError(f"no such file: {path}")
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        raise PaperAccessError(f"cannot read {path}: {exc}") from exc

    confirmed, candidates = held_ids(store_root)
    unknown: set[tuple[str, str]] = set()
    stated: dict[tuple[str, str], str] = {}
    for kind, value, start, end in find_id_spans(text):
        if value in confirmed.get(kind, set()):
            continue
        if value in candidates.get(kind, {}):
            if not hedged(text, start, end):
                stated[(kind, value)] = candidates[kind][value]
            continue
        unknown.add((kind, value))

    problems: list[dict[str, Any]] = [
        {"kind": kind, "value": value, "problem": "not_in_store"}
        for kind, value in sorted(unknown)
    ]
    problems += [
        {"kind": kind, "value": value, "problem": "unconfirmed", "candidate_for": source}
        for (kind, value), source in sorted(stated.items())
    ]
    return problems


def describe(
    problems: list[dict[str, Any]], document: str | Path, store_root: str | Path
) -> str:
    """The message a hook prints when a document cites something it should not."""
    name = Path(document).name
    unknown = [p for p in problems if p.get("problem", "not_in_store") == "not_in_store"]
    stated = [p for p in problems if p.get("problem") == "unconfirmed"]
    lines: list[str] = []
    if unknown:
        lines += [
            f"{len(unknown)} identifier(s) in {name} are not in the paper store at {store_root}:",
            "",
        ]
        lines += [f"  {p['kind'].upper()} {p['value']}" for p in unknown]
        lines += [
            "",
            "An identifier that is not in the store was not retrieved, which means it "
            "was recalled rather than read. Either fetch the paper —",
            "",
            "  paper-access fetch --store <store> --id <id>",
            "",
            "— or take the citation out. Do not correct it from memory.",
        ]
    if stated:
        if lines:
            lines.append("")
        lines += [
            f"{len(stated)} identifier(s) in {name} are search candidates nobody has "
            "confirmed, written as if they were the paper:",
            "",
        ]
        lines += [
            f"  {p['kind'].upper()} {p['value']} (a candidate for {p['candidate_for']!r})"
            for p in stated
        ]
        lines += [
            "",
            "Put the candidate to the user. Once they confirm it, fetch the paper by "
            "that identifier, which records it as confirmed —",
            "",
            "  paper-access fetch --store <store> --id <id>",
            "",
            '— or write it as the question it still is: "may be PMID: n; please confirm".',
        ]
    return "\n".join(lines)
