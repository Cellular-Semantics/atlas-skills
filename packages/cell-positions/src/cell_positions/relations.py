"""Literature relations, the tests that bear on them, and the verdict their results give.

This is the table in issue #66, written down so that it is the same table the
skill reads and the evidence check enforces. Choosing the relation a sentence
asserts, the types it names and the level is the skill's judgement; given
those and the scores, the verdict is not.
"""

from __future__ import annotations

RELATIONS = {
    "among": "a is found among / within b: a's cells inside b's territory, not the reverse (Layer 1).",
    "intermingles": "a and b intermingle: they share territory (Layer 1) and their cells are neighbours more "
                    "than the local baseline (Layer 2).",
    "adjacent": "a is adjacent to b: low territory overlap (Layer 1) with neighbour enrichment at the "
                "boundary (Layer 2).",
    "same_region": "a and b occupy the same region: high territory overlap (Layer 1).",
    "confined_to_region": "a is confined to a CCF region: distance-from-region profile.",
}

#: Which tests each relation needs.
NEEDS = {"among": (1,), "intermingles": (1, 2), "adjacent": (1, 2), "same_region": (1,),
         "confined_to_region": ("region",)}

_L1_SHARED = {"≈", "a⊂b", "b⊂a"}
_L2_UP = {"enriched", "weakly_enriched"}
_UNRATED = {"diffuse", "not_assessable"}


def verdict(relation: str, results: dict) -> str:
    """supports, contradicts or insufficient, from ``results``: {1: category, 2: category, "region": verdict}."""
    if relation not in NEEDS:
        raise ValueError(f"unknown relation {relation!r}; use one of {', '.join(RELATIONS)}")
    got = {k: results.get(k) for k in NEEDS[relation]}
    if any(v is None for v in got.values()):
        return "insufficient"
    if relation == "confined_to_region":
        v = got["region"]
        if v in ("confined", "confined_with_registration_tail", "confined_with_noise"):
            return "supports"
        if v in ("multi_region", "elsewhere", "scattered", "diffuse"):
            return "contradicts"
        return "insufficient"
    l1 = got[1]
    if l1 in _UNRATED:
        return "insufficient"
    if relation == "among":
        return {"a⊂b": "supports", "≈": "supports", "b⊂a": "contradicts", "disjoint": "contradicts"}.get(l1, "insufficient")
    if relation == "same_region":
        return "supports" if l1 in _L1_SHARED else "contradicts" if l1 == "disjoint" else "insufficient"
    l2 = got[2]
    if l2 == "not_assessable":
        return "insufficient"
    if relation == "intermingles":
        if l1 == "disjoint" or l2 in ("depleted", "weakly_depleted"):
            return "contradicts"
        return "supports" if l1 in _L1_SHARED and l2 in _L2_UP else "insufficient"
    if relation == "adjacent":
        if l2 in ("depleted", "weakly_depleted", "neutral") and l1 == "disjoint":
            return "contradicts"
        return "supports" if l1 in ("partial", "disjoint") and l2 in _L2_UP else "insufficient"
    raise AssertionError(relation)
