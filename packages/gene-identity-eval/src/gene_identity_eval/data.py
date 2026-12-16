"""The committed NLM-Gene snapshot: cases, tiers and provenance."""

from __future__ import annotations

import json
import re
from importlib import resources

PACKAGE = "gene_identity_eval"


def _read(name: str) -> str:
    return resources.files(PACKAGE).joinpath(f"data/nlm_gene/{name}").read_text(encoding="utf-8")


def source() -> dict:
    return json.loads(_read("SOURCE.json"))


def cases() -> dict[str, dict]:
    """Every case built from the test split, keyed by id."""
    out = {}
    for line in _read("cases.jsonl").splitlines():
        if line.strip():
            c = json.loads(line)
            out[c["id"]] = c
    return out


def tiers() -> dict[str, dict]:
    """``{tier: {seed, caps, ids}}``."""
    return json.loads(_read("tiers.json"))


def denylist_key(mention: str) -> str:
    """A mention as the denylist compares it: lowercase letters and digits only."""
    return re.sub(r"[^a-z0-9]", "", mention.lower())


def denylist() -> dict:
    """``denylist.json``: the terms removed from scoring, each with its reason and case ids."""
    return json.loads(_read("denylist.json"))


def denied_ids() -> frozenset[str]:
    """Ids of the cases the denylist removes from scoring (``cases()`` still holds them)."""
    return frozenset(i for t in denylist()["terms"] for i in t["case_ids"])


def scored_cases() -> dict[str, dict]:
    """``cases()`` without the denylisted ones."""
    denied = denied_ids()
    return {i: c for i, c in cases().items() if i not in denied}


def tier_cases(tier: str, scored: bool = False) -> dict[str, dict]:
    """A tier's cases. ``scored=True`` drops the denylisted ones; the tier's ids are fixed
    (docs/evals.md rule 6), so the default stays the full tier."""
    all_cases = cases()
    denied = denied_ids() if scored else frozenset()
    return {i: all_cases[i] for i in tiers()[tier]["ids"] if i not in denied}
