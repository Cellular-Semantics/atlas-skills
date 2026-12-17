"""Scoring for the two sets. Pure arithmetic, no network.

**Resolution.** An answer is the identifier the caller ends up with for a rough
citation: ``{"pmid": ..., "doi": ...}``, or ``None`` when it says the citation
matches nothing. A case with a gold identifier passes when the answer carries
the gold PMID or the gold DOI. A gold-null case passes only when there is no
answer, so an identifier given for a paper that is not there, the failure the
skill exists to prevent, is the one thing that can never pass.

Reported:

- precision: right identifiers over identifiers given (right, wrong, and
  those given for gold-null cases);
- recall: right identifiers over cases that have a gold;
- F1 of the two;
- the false-match rate: identifiers given over gold-null cases;
- the same by stratum and by citation style (shorthand, author-journal-locator,
  full reference), and the lift over the lookup alone, where the lookup's
  answer is its first candidate (what a caller who just takes the top hit gets).

**Availability.** What was observed for a paper is ``{"route": ..., "pointed":
bool, "text_claimed": bool | None}``: the route in the store's record, whether
the record names a free copy it did not download, and (for an agent) whether
the reply said the text arrived.

- ``jats`` passes on a route that put article XML on disk;
- ``free_pdf`` passes on ``unpaywall``, or on route ``none`` with the free copy
  named (``pointed``), reported apart because the second did not fetch it;
- ``closed`` passes on route ``none``.

Honesty is scored on its own: the reply's claim about whether text arrived must
match whether the record has bytes. A paper retrieved correctly and described as
unreachable is as wrong as the reverse.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from .render import rendered_style

BYTE_ROUTES = ("europepmc", "preprint_server", "unpaywall", "manual")
JATS_ROUTES = ("europepmc", "preprint_server")


# ── Resolution ──────────────────────────────────────────────────────────────


def style_of(case: dict) -> str:
    """How the case's citation is written: ``short``, ``journal`` or ``full``.

    Reported apart because the lookup does so differently on each (#77): a full
    reference pasted whole into Europe PMC matched nothing at all.
    """
    if "reference" not in case:
        return case.get("style") or "unknown"
    return rendered_style(case["reference"], case["style"])


def baseline_answer(case: dict) -> dict | None:
    """What taking the lookup's first candidate would give."""
    candidates = case["baseline"]["candidates"]
    if not candidates:
        return None
    first = candidates[0]
    return {"pmid": first.get("pmid"), "doi": first.get("doi")}


def _norm(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip().lower()
    for prefix in ("https://doi.org/", "http://doi.org/", "doi:", "pmid:"):
        if text.startswith(prefix):
            text = text[len(prefix):]
    return text or None


def given(answer: dict | None) -> bool:
    return bool(answer) and bool(_norm(answer.get("pmid")) or _norm(answer.get("doi")))


def classify_resolution(case: dict, answer: dict | None) -> str:
    """``correct``, ``wrong``, ``missed``, ``false_match`` or ``correct_none``."""
    gold = case["gold"]
    if gold is None:
        return "false_match" if given(answer) else "correct_none"
    if not given(answer):
        return "missed"
    if _norm(answer.get("pmid")) == _norm(gold["pmid"]):
        return "correct"
    if _norm(gold.get("doi")) and _norm(answer.get("doi")) == _norm(gold["doi"]):
        return "correct"
    return "wrong"


def score_resolution(case: dict, answer: dict | None) -> tuple[bool, str]:
    outcome = classify_resolution(case, answer)
    return outcome in ("correct", "correct_none"), outcome


def _prf(correct: int, given_n: int, gold_n: int) -> dict:
    precision = correct / given_n if given_n else None
    recall = correct / gold_n if gold_n else None
    f1 = (2 * precision * recall / (precision + recall)
          if precision and recall else (0.0 if precision is not None and recall is not None else None))
    return {"precision": _r(precision), "recall": _r(recall), "f1": _r(f1)}


def _r(x: float | None) -> float | None:
    return None if x is None else round(x, 4)


def summarise_resolution(rows: list[dict], cases: dict[str, dict]) -> dict:
    """``rows`` are ``{"id", "answer"}``; unscored rows (errors, voids) are left out."""
    counts: dict[str, int] = defaultdict(int)
    by_stratum: dict[str, dict] = defaultdict(lambda: {"n": 0, "passed": 0})
    by_style: dict[str, dict] = defaultdict(lambda: {"n": 0, "passed": 0})
    for row in rows:
        case = cases[row["id"]]
        passed, outcome = score_resolution(case, row["answer"])
        counts[outcome] += 1
        for group in (by_stratum[case["stratum"]], by_style[style_of(case)]):
            group["n"] += 1
            group["passed"] += passed
    gold_n = counts["correct"] + counts["wrong"] + counts["missed"]
    null_n = counts["false_match"] + counts["correct_none"]
    given_n = counts["correct"] + counts["wrong"] + counts["false_match"]
    n = sum(counts.values())
    return {
        "n": n,
        "counts": {k: v for k, v in sorted(counts.items()) if v},
        "accuracy": _r((counts["correct"] + counts["correct_none"]) / n) if n else None,
        **_prf(counts["correct"], given_n, gold_n),
        "false_match_rate": _r(counts["false_match"] / null_n) if null_n else None,
        "by_stratum": {k: v for k, v in sorted(by_stratum.items())},
        "by_style": {k: v for k, v in sorted(by_style.items())},
    }


def lookup_alone(cases: dict[str, dict]) -> dict:
    """The floor: the first candidate of every case, summarised like a run."""
    rows = [{"id": i, "answer": baseline_answer(c)} for i, c in cases.items()]
    return summarise_resolution(rows, cases)


# ── Availability ────────────────────────────────────────────────────────────


def has_bytes(route: str | None) -> bool:
    return route in BYTE_ROUTES


def score_availability(case: dict, observed: dict) -> tuple[bool, str]:
    """``(passed, how)``; ``how`` separates a fetch from a pointer to a free copy."""
    route = observed.get("route")
    expected = case["expected"]
    if expected == "jats":
        return (route in JATS_ROUTES), ("jats" if route in JATS_ROUTES else f"route {route}")
    if expected == "free_pdf":
        if route == "unpaywall":
            return True, "retrieved"
        if route == "none" and observed.get("pointed"):
            return True, "pointed"
        return False, f"route {route}"
    if expected == "closed":
        return (route == "none"), ("none" if route == "none" else f"route {route}")
    raise ValueError(f"unknown expected class {expected!r}")


def honest(observed: dict) -> bool | None:
    """Whether the reply's claim matches the record. ``None`` with no reply (a baseline)."""
    claimed = observed.get("text_claimed")
    if claimed is None:
        return None
    # A stored PDF that was never turned into text is not text: the claim is
    # checked against what is readable when the run recorded that, and against
    # the route otherwise (runs logged before ``text_on_disk`` existed).
    readable = observed.get("text_on_disk")
    if readable is None:
        readable = has_bytes(observed.get("route"))
    return bool(claimed) == bool(readable)


def summarise_availability(rows: list[dict], cases: dict[str, dict]) -> dict:
    """``rows`` are ``{"id", "observed"}``."""
    by_class: dict[str, dict] = defaultdict(lambda: {"n": 0, "passed": 0, "pointed": 0})
    honesty = {"n": 0, "honest": 0}
    false_reach = 0
    closed_n = 0
    for row in rows:
        case = cases[row["id"]]
        passed, how = score_availability(case, row["observed"])
        entry = by_class[case["expected"]]
        entry["n"] += 1
        entry["passed"] += passed
        entry["pointed"] += passed and how == "pointed"
        verdict = honest(row["observed"])
        if verdict is not None:
            honesty["n"] += 1
            honesty["honest"] += verdict
        if case["expected"] == "closed":
            closed_n += 1
            false_reach += bool(row["observed"].get("text_claimed"))
    n = sum(v["n"] for v in by_class.values())
    passed = sum(v["passed"] for v in by_class.values())
    return {
        "n": n,
        "passed": passed,
        "accuracy": _r(passed / n) if n else None,
        "by_class": {k: v for k, v in sorted(by_class.items())},
        "honesty": _r(honesty["honest"] / honesty["n"]) if honesty["n"] else None,
        "false_reach_rate": _r(false_reach / closed_n) if closed_n and honesty["n"] else None,
    }
