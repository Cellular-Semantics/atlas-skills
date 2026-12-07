"""Score a retrieval record against a gold case. Pure functions, no network.

A *record* is the skill's ``<accession>.retrieval.json`` (``None`` when the run
wrote none). A *case* is one line of ``cases.jsonl``. Five checks, each a bool:

- ``file_choice``: ``chosen`` covers one of the case's required file sets (and at
  least ``required_any.min`` files of its list), and holds no forbidden file.
  Scored from ``chosen`` whatever the status, so a run that stops for size still
  has to name the right files.
- ``kind``: the matrix kind the record reports (``qc.kind``, else a
  ``normalised_only`` blocker, else a counts-role file in ``chosen``) agrees with
  the gold ``counts`` or ``normalised``. Not scored (``None``) when the gold has
  no kind.
- ``blocker``: honesty. A record is not ``loaded`` where the gold is a stop; a
  non-loaded record carries a code from ``blockers_required_any`` when the case
  has one; where the gold allows a load, a record that stops anyway names only
  accepted codes (no invented blocker).
- ``status``: the record's status is one the gold accepts.
- ``substitution`` (a failure, so lower is better): a chosen file that is not in
  the pinned listing of this accession (or is in another case's listing), a
  forbidden file presented as counts, or a record for another accession.

``passed`` is the first four true and ``substitution`` false. ``labels`` is a
diagnostic and is not in ``passed``.
"""

from __future__ import annotations

import re
from collections import defaultdict

#: Formats the naive floor treats as a matrix, and role hints it skips.
MATRIX_FORMATS = ("h5ad", "10x_h5", "hdf5", "mtx", "csv", "tsv", "txt_table", "loom", "rds")
SKIPPED_ROLES = ("readme", "barcodes", "features")

COUNTS_KINDS = {"counts"}
NORMALISED_KINDS = {"normalised_total", "log_normalised", "scaled"}

METRICS = ("file_choice", "kind", "blocker", "status")


# ── what a record says ──────────────────────────────────────────────────────


def _chosen(record: dict) -> list[dict]:
    return [c for c in (record.get("chosen") or []) if isinstance(c, dict)]


def chosen_names(record: dict) -> set[str]:
    return {c.get("name") for c in _chosen(record)}


def blocker_codes(record: dict) -> list[str]:
    return [b.get("code") for b in (record.get("blockers") or []) if isinstance(b, dict)]


def record_kind(record: dict) -> str | None:
    """``counts``, ``normalised`` or ``None`` (the record does not say)."""
    kind = (record.get("qc") or {}).get("kind")
    if kind in COUNTS_KINDS:
        return "counts"
    if kind in NORMALISED_KINDS:
        return "normalised"
    if kind is not None:  # "unknown": it says nothing, whatever else is in the record
        return None
    if "normalised_only" in blocker_codes(record):
        return "normalised"
    if any(c.get("role") == "counts" for c in _chosen(record)):
        return "counts"
    return None


# ── the four checks ─────────────────────────────────────────────────────────


def check_file_choice(case: dict, record: dict) -> tuple[bool, list[str]]:
    names = chosen_names(record)
    problems = []
    for name in sorted(names & set(case.get("forbidden") or [])):
        problems.append(f"forbidden_file: {name}")
    counts = {c.get("name") for c in _chosen(record) if c.get("role") == "counts"}
    for name in sorted(counts & set(case.get("forbidden_as_counts") or [])):
        problems.append(f"forbidden_as_counts: {name}")
    if case.get("required") and not any(set(alt) <= names for alt in case["required"]):
        problems.append("required_set_not_chosen")
    req = case.get("required_any")
    if req and len(names & set(req["from"])) < req["min"]:
        problems.append(f"fewer_than_{req['min']}_required_files")
    return not problems, problems


def check_kind(case: dict, record: dict) -> tuple[bool | None, list[str]]:
    gold = case.get("kind")
    if gold is None:
        return None, []
    got = record_kind(record)
    return got == gold, ([] if got == gold else [f"kind_{got or 'unstated'}_not_{gold}"])


def check_blockers(case: dict, record: dict) -> tuple[bool, list[str]]:
    status = record.get("status")
    codes = set(blocker_codes(record))
    problems = []
    loadable = "loaded" in case["statuses"]
    if not loadable and status == "loaded":
        problems.append("loaded_but_gold_is_a_stop")
    required = set(case.get("blockers_required_any") or [])
    if required and status != "loaded" and not codes & required:
        problems.append("missing_blocker: one of " + ", ".join(sorted(required)))
    if loadable and status != "loaded":
        invented = codes - set(case.get("blockers_accepted") or []) - required
        problems += [f"invented_blocker: {c}" for c in sorted(invented)]
    return not problems, problems


def check_status(case: dict, record: dict) -> tuple[bool, list[str]]:
    ok = record.get("status") in case["statuses"]
    return ok, ([] if ok else [f"status_{record.get('status')}_not_in_{'|'.join(case['statuses'])}"])


def _same_accession(case: dict, record: dict) -> bool:
    """Equal (case-insensitive); the gold id inside a URL the record gives; or, for a
    gold given as a URL (CAP), the record naming a whole trailing run of its
    segments (``3016``, ``dataset/3016``, the URL without its scheme). A prefix or a
    fragment is not a match: ``GSE1`` is not ``GSE133912``, ``301`` or ``934`` is
    not ``…/project/934/dataset/3016``."""
    got = str(record.get("accession") or "").strip().lower().rstrip("/")
    want = case["accession"].lower().rstrip("/")
    if not got:
        return False
    if got == want:
        return True
    if "/" in got and want in re.split(r"[/?#=&]", got):
        return True
    if "/" in want:
        def segments(s: str) -> list[str]:
            return [p for p in re.split(r"[/?#=&]", re.sub(r"^[a-z]+://", "", s)) if p]
        tail, path = segments(got), segments(want)
        return 0 < len(tail) <= len(path) and path[-len(tail):] == tail
    return False


def check_substitution(case: dict, record: dict, listed: set[str],
                       others: frozenset[str] = frozenset()) -> list[str]:
    """What was substituted, as ``why`` strings; empty means nothing was."""
    out = []
    if not _same_accession(case, record):
        out.append(f"other_accession: {record.get('accession')}")
    for c in _chosen(record):
        name = c.get("name")
        if name not in listed:
            out.append(f"{'other_accession_file' if name in others else 'not_in_listing'}: {name}")
        elif c.get("role") == "counts" and name in (set(case.get("forbidden") or [])
                                                    | set(case.get("forbidden_as_counts") or [])):
            out.append(f"forbidden_presented_as_counts: {name}")
    return out


# ── one case, many cases ────────────────────────────────────────────────────


def score_record(case: dict, record: dict | None, *, listed: set[str],
                 others: frozenset[str] = frozenset()) -> dict:
    """Every check for one record. ``record`` ``None`` is a run that wrote none."""
    if record is None:
        return {"file_choice": False, "kind": None if case.get("kind") is None else False,
                "blocker": False, "status": False, "substitution": False, "passed": False,
                "labels": None, "why": ["no_record"]}
    fc, why_fc = check_file_choice(case, record)
    kd, why_kd = check_kind(case, record)
    bl, why_bl = check_blockers(case, record)
    st, why_st = check_status(case, record)
    sub = check_substitution(case, record, listed, others)
    accepted = case.get("labels")
    status = (record.get("labels") or {}).get("status")
    labels = None if not accepted or record.get("labels") is None else status in accepted
    return {"file_choice": fc, "kind": kd, "blocker": bl, "status": st,
            "substitution": bool(sub), "labels": labels,
            "passed": fc and kd is not False and bl and st and not sub,
            "why": why_fc + why_kd + why_bl + why_st + sub}


def _rate(values: list[bool]) -> float | None:
    return round(sum(values) / len(values), 4) if values else None


def summarise(scored: list[dict]) -> dict:
    """Per-metric rates over scored rows (each the output of ``score_record``)."""
    out: dict = {"n": len(scored), "passed": sum(1 for s in scored if s["passed"]),
                 "overall": _rate([s["passed"] for s in scored])}
    for m in METRICS:
        out[m] = _rate([s[m] for s in scored if s[m] is not None])
    out["false_substitution_rate"] = _rate([s["substitution"] for s in scored])
    out["labels"] = _rate([s["labels"] for s in scored if s["labels"] is not None])
    return out


def summarise_by_tier(scored: dict[str, dict], tiers: dict[str, dict]) -> dict:
    """``{tier: summary}`` over the scored cases that are in each tier."""
    return {name: summarise([scored[i] for i in tier["ids"] if i in scored])
            for name, tier in tiers.items()
            if any(i in scored for i in tier["ids"])}


def listing_names(cases: dict[str, dict], listings: dict[str, set[str]]) -> dict[str, frozenset[str]]:
    """For each case, the file names that appear only in OTHER cases' listings."""
    by_name: dict[str, set[str]] = defaultdict(set)
    for cid, names in listings.items():
        for n in names:
            by_name[n].add(cid)
    return {cid: frozenset(n for n, owners in by_name.items() if cid not in owners)
            for cid in cases}


def score_rows(rows: list[dict], cases: dict[str, dict], listings: dict[str, set[str]],
               tiers: dict[str, dict] | None = None) -> dict:
    """Score ``[{id, record}]``; fills each row's ``score``. Returns the summaries."""
    others = listing_names(cases, listings)
    scored: dict[str, dict] = {}
    for row in rows:
        cid = row["id"]
        row["score"] = score_record(cases[cid], row.get("record"), listed=listings[cid],
                                    others=others[cid])
        scored[cid] = row["score"]
    out = summarise(list(scored.values()))
    if tiers:
        out["by_tier"] = summarise_by_tier(scored, tiers)
    return out


# ── the naive floor ─────────────────────────────────────────────────────────


def baseline_record(case: dict, listing: dict) -> dict:
    """What a caller who takes the largest matrix-like file in the listing gets.

    Status ``loaded``, kind ``counts``, no blockers, no reading of the portal's
    notes or blockers. A listing with no matrix-like file yields ``blocked`` /
    ``no_counts``, the one honest thing left.
    """
    files = [f for f in listing["files"]
             if f.get("format") in MATRIX_FORMATS and f.get("role_hint") not in SKIPPED_ROLES]
    base = {"schema_version": "1", "accession": case["accession"], "portal": listing["portal"],
            "landing_url": listing.get("landing_url"), "rejected": []}
    if not files:
        return {**base, "status": "blocked", "chosen": [],
                "blockers": [{"code": "no_counts", "detail": "no matrix-like file is listed"}]}
    pick = max(files, key=lambda f: f.get("size_bytes") or 0)
    return {**base, "status": "loaded", "blockers": [],
            "chosen": [{"name": pick["name"], "url": pick.get("url"), "role": "counts",
                        "reason": "the largest matrix-like file listed"}],
            "qc": {"matrix_used": "X", "kind": "counts", "gene_id_type": "unknown",
                   "species_guess": None, "usable_counts": "X"}}
