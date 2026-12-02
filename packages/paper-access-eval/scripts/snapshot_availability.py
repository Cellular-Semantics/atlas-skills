#!/usr/bin/env python3
"""Rebuild the committed availability snapshot. Dev-only, network, a few minutes.

    python scripts/snapshot_availability.py

Writes, under ``src/paper_access_eval/data/availability/``:

- ``cases.jsonl``: one case per paper, with what is known about where its text
  can be had, frozen on the snapshot date;
- ``tiers.json``: the scored tier (every case: the classes are balanced);
- ``SOURCE.json``: the queries, the seed, the date, and the limits.

Three classes, decided from Europe PMC and Unpaywall on the snapshot date:

- ``jats``: Europe PMC holds the open-access article XML.
- ``free_pdf``: Europe PMC does not, but Unpaywall names an open-access PDF.
- ``closed``: neither. Unpaywall finds no open-access copy at all.

Open-access status drifts (a paper goes open after an embargo), so the truth is
dated. The runner re-checks any case it scores as wrong against the live
services and reports that as drift, not failure.

Unpaywall wants a contact address on every request. This script sends a generic
one, not anybody's.
"""
from __future__ import annotations

import json
import random
import sys
import time
import urllib.parse
import urllib.request
from collections import Counter
from datetime import date
from pathlib import Path

PKG = Path(__file__).resolve().parent.parent / "src" / "paper_access_eval"

EPMC = "https://www.ebi.ac.uk/europepmc/webservices/rest"
UNPAYWALL = "https://api.unpaywall.org/v2"
CONTACT = "paper-access-eval@example.org"
SEED = 20261203
TOPIC = '(neuroscience OR "single-cell" OR "cell type")'
YEAR = "PUB_YEAR:2022"
PER_CLASS = 25
QUERIES = {
    "jats": f"OPEN_ACCESS:Y AND HAS_FT:Y AND SRC:MED AND {YEAR} AND {TOPIC}",
    "closed": f"OPEN_ACCESS:N AND HAS_FT:N AND SRC:MED AND {YEAR} AND {TOPIC}",
}


PAUSE = 0.35


def get(url: str, params: dict | None = None, tries: int = 8, allow_404: bool = False):
    if params:
        url += "?" + urllib.parse.urlencode(params)
    for n in range(tries):
        try:
            time.sleep(PAUSE)
            req = urllib.request.Request(url, headers={"User-Agent": "paper-access-eval snapshot"})
            with urllib.request.urlopen(req, timeout=60) as resp:
                return json.load(resp)
        except urllib.error.HTTPError as exc:
            if allow_404 and exc.code in (404, 422):
                return None
            if n == tries - 1:
                raise
        except Exception:
            if n == tries - 1:
                raise
        time.sleep(min(60, 3 * 2**n))
    raise AssertionError


def pool(query: str) -> list[dict]:
    out = get(f"{EPMC}/search", {"query": query, "format": "json", "pageSize": 1000,
                                  "resultType": "core"})
    rows = [r for r in out["resultList"]["result"] if r.get("pmid") and r.get("doi")]
    rows.sort(key=lambda r: r["pmid"])
    return rows


def unpaywall(doi: str) -> dict | None:
    return get(f"{UNPAYWALL}/{urllib.parse.quote(doi)}", {"email": CONTACT}, allow_404=True)


def truth(row: dict, up: dict | None) -> dict:
    best = (up or {}).get("best_oa_location") or {}
    return {
        "in_epmc": row.get("inEPMC") == "Y",
        "epmc_open_access": row.get("isOpenAccess") == "Y",
        "unpaywall_is_oa": bool((up or {}).get("is_oa")),
        "unpaywall_oa_status": (up or {}).get("oa_status"),
        "unpaywall_pdf": bool(best.get("url_for_pdf")),
        "unpaywall_host_type": best.get("host_type"),
    }


def main() -> int:
    rng = random.Random(SEED)
    cases: list[dict] = []
    seen: set[str] = set()

    def add(row: dict, klass: str, t: dict) -> None:
        seen.add(row["pmid"])
        cases.append({
            "kind": klass,
            "expected": klass,
            "pmid": row["pmid"], "doi": row["doi"].lower(), "pmcid": row.get("pmcid"),
            "title": (row.get("title") or "").rstrip("."), "journal": row.get("journalTitle"),
            "year": int(row["pubYear"]) if str(row.get("pubYear", "")).isdigit() else None,
            "truth": t,
        })

    jats = pool(QUERIES["jats"])
    rng.shuffle(jats)
    for row in jats:
        if sum(c["kind"] == "jats" for c in cases) >= PER_CLASS:
            break
        t = truth(row, None)
        if t["epmc_open_access"] and t["in_epmc"] and row.get("pmcid"):
            add(row, "jats", t)

    closed_pool = pool(QUERIES["closed"])
    rng.shuffle(closed_pool)
    stats: Counter = Counter()
    for row in closed_pool:
        done_closed = sum(c["kind"] == "closed" for c in cases) >= PER_CLASS
        done_pdf = sum(c["kind"] == "free_pdf" for c in cases) >= PER_CLASS
        if done_closed and done_pdf:
            break
        if row["pmid"] in seen:
            continue
        up = unpaywall(row["doi"])
        t = truth(row, up)
        if t["epmc_open_access"]:
            stats["epmc open after all"] += 1
            continue
        if not t["unpaywall_is_oa"] and not done_closed:
            add(row, "closed", t)
        elif t["unpaywall_is_oa"] and t["unpaywall_pdf"] and not done_pdf:
            add(row, "free_pdf", t)
        else:
            stats["skipped (class full or ambiguous)"] += 1

    cases.sort(key=lambda c: (c["kind"], c["pmid"]))
    for n, c in enumerate(cases, 1):
        c["id"] = f"av-{n:03d}"
    out = PKG / "data" / "availability"
    out.mkdir(parents=True, exist_ok=True)
    (out / "cases.jsonl").write_text(
        "".join(json.dumps(c, ensure_ascii=False) + "\n" for c in cases), encoding="utf-8")
    (out / "tiers.json").write_text(json.dumps(
        {"l4": {"seed": SEED, "caps": {"each class": PER_CLASS}, "ids": [c["id"] for c in cases]}},
        indent=2) + "\n", encoding="utf-8")
    (out / "SOURCE.json").write_text(json.dumps({
        "snapshot_date": date.today().isoformat(),
        "sources": ["Europe PMC REST API (search, core)", "Unpaywall API v2"],
        "queries": QUERIES, "seed": SEED, "per_class": PER_CLASS,
        "n_cases": len(cases), "by_class": dict(Counter(c["kind"] for c in cases)),
        "skipped": dict(stats),
        "licence": "Bibliographic facts and open-access status from Europe PMC and Unpaywall "
                   "(Unpaywall data is CC0). The cases hold no article text.",
        "limits": "Open-access status drifts. The truth is as of snapshot_date; the runner "
                  "re-checks misses live. 'free_pdf' means Unpaywall names a PDF, not that a "
                  "script can download it: some hosts refuse scripts.",
    }, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(dict(Counter(c["kind"] for c in cases))), file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
