#!/usr/bin/env python3
"""Rebuild the committed resolution snapshot. Dev-only, network, a few minutes.

    python scripts/snapshot_resolution.py --work /tmp/res

Needs paper-access installed beside this package: the baseline *is* its
``resolve``. Writes, under ``src/paper_access_eval/data/resolution/``:

- ``cases.jsonl``: one case per rough citation (see below), with what
  ``paper-access resolve`` alone answers as ``baseline``;
- ``tiers.json``: the scored tiers, a seeded stratified sample;
- ``SOURCE.json``: where the cases came from, the date, and what was excluded.

Where the cases come from. A seeded sample of open-access papers is taken from
Europe PMC. Each paper's reference list is read from Europe PMC's
``/references`` endpoint, and two kinds of entry are used:

- **linked** entries carry a PubMed ID that the publisher's deposit and Europe
  PMC's matching agree on (``match: Y``). That PMID, and its DOI from the
  PubMed record, are the gold. The gold is as good as that linkage: it is not a
  manual annotation.
- **unlinked** entries (no PubMed ID) would be real references to papers Europe
  PMC does not hold, gold-null only if a title search also finds nothing. In
  practice the endpoint returns matched references only, so this finds none (0
  of 2,598 entries pulled) and is kept in case that changes.

A few **chimeras** are made as well: one paper's first author with another
paper's title and journal. No such paper exists, and a search for it returns the
title's real paper, which is the failure being tested. They are synthetic and
are labelled so.

Rough citations are rendered from the structured entry (``render.py``).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
import time
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
PKG = HERE.parent / "src" / "paper_access_eval"
sys.path.insert(0, str(PKG.parent))

from paper_access_eval import render  # noqa: E402

EPMC = "https://www.ebi.ac.uk/europepmc/webservices/rest"
SEED = 20261202
CITING_QUERY = (
    'OPEN_ACCESS:Y AND HAS_REFLIST:Y AND SRC:MED AND PUB_YEAR:2021 AND ("single-cell" '
    'OR "transcriptomic" OR "cell type")'
)
N_CITING = 30
PER_PAPER = {"linked": 5, "unlinked": 2}
N_CHIMERA = 20

#: The tier's caps by stratum. A tier is a seeded sample, capped.
TIER_CAPS = {
    "top1": 30,
    "in-candidates": 30,
    "missed": 40,
    "null-unresolved": 20,
    "null-candidates": 20,
    "chimera": 20,
}


CACHE: Path | None = None  # set from --work: raw responses, so a rerun resumes
PAUSE = 0.35


def get(url: str, params: dict | None = None, tries: int = 8) -> dict:
    if params:
        url += "?" + urllib.parse.urlencode(params)
    cached = CACHE / (hashlib.sha1(url.encode()).hexdigest() + ".json") if CACHE else None
    if cached is not None and cached.exists():
        return json.loads(cached.read_text(encoding="utf-8"))
    for n in range(tries):
        try:
            time.sleep(PAUSE)
            req = urllib.request.Request(url, headers={"User-Agent": "paper-access-eval snapshot"})
            with urllib.request.urlopen(req, timeout=60) as resp:
                out = json.load(resp)
            if cached is not None:
                cached.write_text(json.dumps(out), encoding="utf-8")
            return out
        except Exception:
            if n == tries - 1:
                raise
            time.sleep(min(60, 3 * 2**n))  # a 503 is the service asking for room
    raise AssertionError


def citing_papers(rng: random.Random) -> list[dict]:
    found = get(f"{EPMC}/search", {"query": CITING_QUERY, "format": "json",
                                   "pageSize": 1000, "resultType": "lite"})
    pool = [r for r in found["resultList"]["result"] if r.get("pmcid")]
    pool.sort(key=lambda r: r["pmcid"])  # order must not depend on the service's ranking
    rng.shuffle(pool)
    return [{"pmcid": r["pmcid"], "pmid": r.get("pmid"), "title": r.get("title")}
            for r in pool[:N_CITING]]


def references(pmcid: str) -> list[dict]:
    out = get(f"{EPMC}/PMC/{pmcid}/references", {"format": "json", "pageSize": 1000})
    return (out.get("referenceList") or {}).get("reference") or []


def usable(ref: dict) -> bool:
    return bool(ref.get("title") and ref.get("authorString") and ref.get("pubYear")
                and (ref.get("journalAbbreviation") or ref.get("journal"))
                and ref.get("citationType") == "JOURNAL ARTICLE")


def structured(ref: dict) -> dict:
    return {
        "authors": ref["authorString"].strip(),
        "title": render.clean_title(ref["title"]),
        "journal": ref.get("journalAbbreviation") or ref.get("journal"),
        "year": ref["pubYear"],
        "volume": ref.get("volume"),
        "issue": ref.get("issue"),
        "pages": ref.get("pageInfo"),
    }


def pubmed_record(pmid: str) -> dict | None:
    out = get(f"{EPMC}/search", {"query": f"EXT_ID:{pmid} AND SRC:MED", "format": "json",
                                 "resultType": "core"})
    rows = out["resultList"]["result"]
    return rows[0] if rows else None


def title_hits(title: str) -> int:
    words = " ".join(render.clean_title(title).split())
    q = 'TITLE:"' + words.replace('"', " ") + '"'
    return int(get(f"{EPMC}/search", {"query": q, "format": "json", "resultType": "idlist"})["hitCount"])


def baseline_for(citation: str, resolve) -> dict:
    # paper-access's search returns nothing on a network error, which reads as
    # "no match". Ask again before believing an empty answer.
    for _ in range(2):
        result = resolve(citation, limit=5)
        if result["status"] != "unresolved":
            break
        time.sleep(3)
    cands = result.get("candidates") or []
    return {
        "status": result["status"],
        "candidates": [{k: c.get(k) for k in ("pmid", "doi", "pmcid")} for c in cands],
    }


def stratum(case: dict) -> str:
    b = case["baseline"]
    if case["kind"] == "chimera":
        return "chimera"
    gold = case["gold"]
    if gold is None:
        return "null-unresolved" if b["status"] == "unresolved" else "null-candidates"
    ids = [c["pmid"] for c in b["candidates"]]
    if ids and ids[0] == gold["pmid"]:
        return "top1"
    return "in-candidates" if gold["pmid"] in ids else "missed"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--work", type=Path, required=True, help="scratch directory for the raw pulls")
    args = ap.parse_args()
    args.work.mkdir(parents=True, exist_ok=True)
    global CACHE
    CACHE = args.work

    from paper_access.waterfall import resolve  # dev-only dependency

    rng = random.Random(SEED)
    citing = citing_papers(rng)
    print(f"{len(citing)} citing papers", file=sys.stderr)

    linked: list[dict] = []
    unlinked: list[dict] = []
    for paper in citing:
        refs = [r for r in references(paper["pmcid"]) if usable(r)]
        lk = [r for r in refs if r.get("source") == "MED" and str(r.get("id", "")).isdigit()
              and r.get("match") == "Y"]
        ul = [r for r in refs if not str(r.get("id", "")).isdigit() or r.get("source") != "MED"]
        rng.shuffle(lk)
        rng.shuffle(ul)
        for r in lk[: PER_PAPER["linked"]]:
            linked.append({"citing": paper["pmcid"], "ref": r})
        for r in ul[: PER_PAPER["unlinked"]]:
            unlinked.append({"citing": paper["pmcid"], "ref": r})
    print(f"{len(linked)} linked, {len(unlinked)} unlinked references", file=sys.stderr)

    cases: list[dict] = []
    seen_pmids: set[str] = set()
    excluded: Counter = Counter()
    for item in linked:
        ref = item["ref"]
        pmid = str(ref["id"])
        if pmid in seen_pmids:
            excluded["duplicate gold PMID"] += 1
            continue
        record = pubmed_record(pmid)
        if record is None:
            excluded["PMID not found in Europe PMC"] += 1
            continue
        seen_pmids.add(pmid)
        cases.append({
            "kind": "linked", "citing": item["citing"], "cited_order": ref.get("citedOrder"),
            "reference": structured(ref),
            "gold": {"pmid": pmid, "doi": (record.get("doi") or "").lower() or None,
                     "pmcid": record.get("pmcid"), "title": render.clean_title(record.get("title") or "")},
        })
    for item in unlinked:
        ref = item["ref"]
        if title_hits(ref["title"]) > 0:
            excluded["unlinked, but Europe PMC finds its title"] += 1
            continue
        cases.append({"kind": "unlinked", "citing": item["citing"],
                      "cited_order": ref.get("citedOrder"), "reference": structured(ref),
                      "gold": None})

    pool = [c for c in cases if c["kind"] == "linked"]
    made = 0
    attempts = 0
    max_attempts = N_CHIMERA * 20
    while made < N_CHIMERA and attempts < max_attempts:
        attempts += 1
        a, b = rng.sample(pool, 2)
        if render.surname(a["reference"]["authors"]) == render.surname(b["reference"]["authors"]):
            # A same-surname pair reads as one real paper, not a chimera: resampled,
            # not skipped, so a collision never silently shrinks the chimera count.
            continue
        ref = dict(b["reference"])
        ref["authors"] = a["reference"]["authors"].split(",")[0].strip() + "."
        ref["volume"] = ref["issue"] = ref["pages"] = None
        cases.append({"kind": "chimera", "citing": None, "cited_order": None,
                      "reference": ref, "gold": None,
                      "made_from": [a["gold"]["pmid"], b["gold"]["pmid"]]})
        made += 1
    if made < N_CHIMERA:
        print(f"warning: only {made}/{N_CHIMERA} chimera cases made "
              f"({max_attempts} attempts exhausted by surname collisions)", file=sys.stderr)

    cases.sort(key=lambda c: (c["kind"], str(c["citing"]), c["cited_order"] or 0,
                              c["reference"]["title"]))
    for n, case in enumerate(cases, 1):
        case["id"] = f"res-{n:04d}"
        case["style"] = render.style_for(case["id"])
        case["citation"] = render.render(case["reference"], case["style"])
    # The lookup is slow (a search each), so ask for several at a time.
    with ThreadPoolExecutor(max_workers=6) as pool:
        baselines = list(pool.map(lambda c: baseline_for(c["citation"], resolve), cases))
    for case, baseline in zip(cases, baselines, strict=True):
        case["baseline"] = baseline
        case["stratum"] = stratum(case)
        print(case["id"], case["stratum"], "|", case["citation"][:70], file=sys.stderr)

    by = defaultdict(list)
    for c in cases:
        by[c["stratum"]].append(c["id"])
    tiers = {"l4": {"seed": SEED, "caps": TIER_CAPS, "ids": []}}
    pick = random.Random(SEED + 1)
    for name, ids in sorted(by.items()):
        ids = sorted(ids)
        pick.shuffle(ids)
        tiers["l4"]["ids"] += sorted(ids[: TIER_CAPS.get(name, 0)])
    tiers["l4"]["ids"].sort()

    out = PKG / "data" / "resolution"
    out.mkdir(parents=True, exist_ok=True)
    (out / "cases.jsonl").write_text(
        "".join(json.dumps(c, ensure_ascii=False) + "\n" for c in cases), encoding="utf-8")
    (out / "tiers.json").write_text(json.dumps(tiers, indent=2) + "\n", encoding="utf-8")
    (out / "SOURCE.json").write_text(json.dumps({
        "snapshot_date": date.today().isoformat(),
        "source": "Europe PMC REST API (references, search)",
        "citing_query": CITING_QUERY, "seed": SEED,
        "citing_papers": citing,
        "per_paper": PER_PAPER, "n_chimera": N_CHIMERA,
        "n_cases": len(cases),
        "by_kind": dict(Counter(c["kind"] for c in cases)),
        "by_stratum": {k: len(v) for k, v in sorted(by.items())},
        "excluded": dict(excluded),
        "licence": "Reference metadata from Europe PMC (open-access articles); bibliographic "
                   "facts. The cases are derived, not copied articles.",
        "limits": "Gold is Europe PMC's own reference linkage (match=Y), not a manual annotation. "
                  "The /references endpoint returns matched references only, so there are no "
                  "unlinked gold-null cases and the gold-null cases are the synthetic chimeras alone.",
    }, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({k: len(v) for k, v in sorted(by.items())}), file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
