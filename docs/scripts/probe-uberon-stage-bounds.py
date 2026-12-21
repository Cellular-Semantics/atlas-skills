# /// script
# requires-python = ">=3.11"
# dependencies = ["httpx"]
# ///
"""Reproduce every number in the "mature equivalent" section of
docs/uberon-developmental-survey-brief.md.

Queries Ubergraph directly over SPARQL. Nothing here is specific to a skill;
it exists so the brief's figures can be re-run against a later Uberon release.

Usage:  uv run docs/scripts/probe-uberon-stage-bounds.py
"""

from __future__ import annotations

import collections
import sys
import time

import httpx

ENDPOINT = "https://ubergraph.apps.renci.org/sparql"
OBO = "http://purl.obolibrary.org/obo/"
NONRED = "http://reasoner.renci.org/nonredundant"

STARTS_AFTER = "RO_0002496"  # existence starts during or after
ENDS_BEFORE = "RO_0002497"  # existence ends during or before
DEVELOPS_FROM = "RO_0002202"
LIFE_CYCLE_STAGE = "UBERON_0000105"

# Hand-supplied temporal order over the species-neutral life cycle stages.
# Uberon does NOT assert precedes/preceded_by between the embryonic sub-stages,
# so this ordering cannot be derived from the ontology -- see the brief.
# Index = position in time. Ancestors of other stages are given a position that
# makes them the *weakest* bound in whichever direction they are used.
STAGE_ORDER = [
    "zygote stage",
    "cleavage stage",
    "2 cell stage",
    "4 cell stage",
    "8 cell stage",
    "blastula stage",
    "gastrula stage",
    "neurula stage",
    "organogenesis stage",
    "pharyngula stage",
    "late embryonic stage",
    "embryo stage",
    "post-embryonic stage",
    "larval stage",
    "pupal stage",
    "nursing stage",
    "fully formed stage",
    "sexually immature stage",
    "neonate stage",
    "infant stage",
    "juvenile stage",
    "post-juvenile adult stage",
    "prime adult stage",
    "late adult stage",
    "death stage",
]
RANK = {s: float(i) for i, s in enumerate(STAGE_ORDER)}
# "embryo stage" and "life cycle" subsume other stages rather than sitting
# between them: as a *start* bound they are the weakest possible claim, as an
# *end* bound they sit at the close of the embryonic period.
START_RANK = dict(RANK) | {"embryo stage": -1.0, "life cycle": -2.0}
END_RANK = dict(RANK) | {"embryo stage": 11.5, "fully formed stage": 16.5, "life cycle": 99.0}


def query(sparql: str, retries: int = 4) -> list[dict[str, str]]:
    """Run a SPARQL select, returning rows as {var: plain string}."""
    for attempt in range(retries):
        try:
            r = httpx.post(
                ENDPOINT,
                data={"query": sparql},
                headers={"Accept": "application/sparql-results+json"},
                timeout=300,
            )
            r.raise_for_status()
        except (httpx.HTTPError, httpx.TransportError) as exc:
            if attempt == retries - 1:
                raise
            print(f"  retry {attempt + 1} after {exc}", file=sys.stderr)
            time.sleep(2**attempt)
            continue
        out = r.json()["results"]["bindings"]
        return [{k: v["value"].removeprefix(OBO) for k, v in row.items()} for row in out]
    raise AssertionError("unreachable")


def bounds(predicate: str) -> dict[str, set[str]]:
    """term -> set of stage-class bounds asserted under `predicate`.

    Read from the nonredundant graph, so these are the asserted bounds rather
    than their subsumption closure. Targets are restricted to life cycle stage
    classes; the same predicates also point at GO processes, which carry the
    same information in a vocabulary with no temporal order at all.
    """
    rows = query(f"""
        PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
        SELECT ?s ?ol WHERE {{
          GRAPH <{NONRED}> {{ ?s <{OBO}{predicate}> ?o . }}
          ?o rdfs:subClassOf* <{OBO}{LIFE_CYCLE_STAGE}> .
          ?o rdfs:label ?ol .
          FILTER(STRSTARTS(STR(?s), "{OBO}UBERON_"))
        }}
    """)
    d: dict[str, set[str]] = collections.defaultdict(set)
    for row in rows:
        d[row["s"]].add(row["ol"])
    return d


def develops_from() -> tuple[list[tuple[str, str]], dict[str, str]]:
    """(successor, precursor) pairs over direct Uberon-to-Uberon edges, plus labels."""
    rows = query(f"""
        PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
        SELECT ?s ?sl ?o ?ol WHERE {{
          GRAPH <{NONRED}> {{ ?s <{OBO}{DEVELOPS_FROM}> ?o . }}
          ?s rdfs:label ?sl . ?o rdfs:label ?ol .
          FILTER(STRSTARTS(STR(?s), "{OBO}UBERON_"))
          FILTER(STRSTARTS(STR(?o), "{OBO}UBERON_"))
        }}
    """)
    labels = {}
    edges = []
    for row in rows:
        labels[row["s"]] = row["sl"]
        labels[row["o"]] = row["ol"]
        edges.append((row["s"], row["o"]))
    return edges, labels


def stage_ordering_edges() -> list[tuple[str, str, str]]:
    """Any temporal-ordering edge asserted between two life cycle stages."""
    rows = query(f"""
        PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
        SELECT ?sl ?pl ?ol WHERE {{
          GRAPH <{NONRED}> {{ ?s ?p ?o . }}
          ?s rdfs:subClassOf* <{OBO}{LIFE_CYCLE_STAGE}> .
          ?o rdfs:subClassOf* <{OBO}{LIFE_CYCLE_STAGE}> .
          ?s rdfs:label ?sl . ?o rdfs:label ?ol . ?p rdfs:label ?pl .
          VALUES ?p {{ <{OBO}BFO_0000063> <{OBO}RO_0002087> }}
        }}
    """)
    return sorted({(r["sl"], r["pl"].removesuffix("@en"), r["ol"]) for r in rows})


def transitive_terminals(succ: dict[str, set[str]], start: str) -> set[str]:
    """Terms reachable from `start` by develops_from that have no successor of
    their own -- the candidate mature equivalents."""
    seen = {start}
    stack = [start]
    out = set()
    while stack:
        node = stack.pop()
        for nxt in succ.get(node, ()):
            if nxt not in seen:
                seen.add(nxt)
                stack.append(nxt)
        if node != start and node not in succ:
            out.add(node)
    return out


def main() -> None:
    print("== stage ordering available in Uberon ==")
    ordering = stage_ordering_edges()
    embryonic = {
        "zygote stage", "cleavage stage", "blastula stage", "gastrula stage",
        "neurula stage", "organogenesis stage", "pharyngula stage", "late embryonic stage",
    }
    intra = [e for e in ordering if e[0] in embryonic and e[2] in embryonic]
    print(f"ordering edges between life cycle stages: {len(ordering)}")
    print(f"  of those, between two embryonic sub-stages: {len(intra)}")
    for e in intra:
        print(f"    {e[0]} {e[1]} {e[2]}")

    print("\n== tightest start bound per term ==")
    sb = bounds(STARTS_AFTER)
    tight_start = {s: max(v, key=lambda o: START_RANK[o]) for s, v in sb.items()}
    print(f"Uberon terms with >=1 life-cycle-stage start bound: {len(sb)}")
    per_term = collections.Counter(len(v) for v in sb.values())
    print(f"  distinct bounds per term: {dict(sorted(per_term.items()))}")
    for stage, n in collections.Counter(tight_start.values()).most_common():
        print(f"  {n:5d}  {stage}")
    later = sum(1 for s in tight_start.values() if START_RANK[s] > START_RANK["organogenesis stage"])
    print(f"  tighter than organogenesis stage: {later}")

    print("\n== tightest end bound per term ==")
    eb = bounds(ENDS_BEFORE)
    tight_end = {s: min(v, key=lambda o: END_RANK[o]) for s, v in eb.items()}
    print(f"Uberon terms with >=1 life-cycle-stage end bound: {len(eb)}")
    for stage, n in collections.Counter(tight_end.values()).most_common():
        print(f"  {n:5d}  {stage}")
    closes = {s for s, b in tight_end.items() if END_RANK[b] <= END_RANK["embryo stage"]}
    print(f"  closes by end of the embryonic period: {len(closes)}")

    print("\n== develops_from, read in the developmental -> mature direction ==")
    edges, labels = develops_from()
    succ: dict[str, set[str]] = collections.defaultdict(set)
    pred: dict[str, set[str]] = collections.defaultdict(set)
    for s, o in edges:
        succ[o].add(s)
        pred[s].add(o)
    print(f"direct Uberon-to-Uberon develops_from edges: {len(edges)}")
    print(f"terms with >=1 direct successor (query runs forwards): {len(succ)}")
    print(f"terms with >=1 direct precursor (query runs backwards): {len(pred)}")
    fan = collections.Counter(len(v) for v in succ.values())
    print(f"  successor fan-out: {dict(sorted(fan.items()))}")
    term_counts = collections.Counter(len(transitive_terminals(succ, p)) for p in succ)
    print(f"  resolving to exactly one terminal term: {term_counts[1]} / {len(succ)}")
    print(f"  terminal-count distribution: {dict(sorted(term_counts.items()))}")

    print("\n== does the tight reading survive develops_from monotonicity? ==")
    both = ok = equal = viol = 0
    examples = []
    for s, o in edges:
        if s in tight_start and o in tight_start:
            both += 1
            a, b = START_RANK[tight_start[s]], START_RANK[tight_start[o]]
            if a < b:
                viol += 1
                examples.append((labels[s], tight_start[s], labels[o], tight_start[o]))
            elif a == b:
                equal += 1
            else:
                ok += 1
    print(f"edges with a tight start bound at both ends: {both} / {len(edges)}")
    print(f"  successor strictly later: {ok}   equal: {equal}   successor earlier: {viol}")
    for e in examples[:8]:
        print(f"    {e[0]} ({e[1]}) develops_from {e[2]} ({e[3]})")

    print("\n== gain from propagating start bounds along develops_from ==")
    # M develops_from D entails start(M) >= start(D). Uberon asserts this
    # nowhere and no OWL reasoner derives it, so compute the fixpoint here.
    # `via` records which precursor supplied the winning bound.
    unrank = {v: k for k, v in START_RANK.items()}
    cur = {s: START_RANK[b] for s, b in tight_start.items()}
    via: dict[str, str] = {}
    iterations = 0
    for iterations in range(1, 21):
        changed = False
        for s in sorted(pred):          # sorted: ties in `via` must be stable
            for p in sorted(pred[s]):
                if p in cur and cur[p] > cur.get(s, -99.0):
                    cur[s] = cur[p]
                    via[s] = p
                    changed = True
        if not changed:
            break
    tightened = sorted(
        (s for s in tight_start if cur[s] > START_RANK[tight_start[s]]),
        key=lambda s: labels.get(s, s),
    )
    gained = sorted((s for s in cur if s not in tight_start), key=lambda s: labels.get(s, s))
    print(f"fixpoint after {iterations} iterations")
    print(f"terms whose bound tightens: {len(tightened)}")
    print(f"terms that gain a bound where they had none: {len(gained)}")

    org = START_RANK["organogenesis stage"]
    useful = sum(1 for s in gained if cur[s] >= org)
    print(f"  of those gains, at organogenesis stage or tighter: {useful}")
    print(f"  weaker than organogenesis, i.e. near-vacuous: {len(gained) - useful}")

    # Where does the noise come from? Walk each gain back up its `via` chain to
    # the term that actually carried an asserted bound. If a handful of source
    # axioms account for most of the vacuous gains, the fix is in Uberon.
    def source_of(term: str) -> str:
        seen = set()
        while term in via and term not in seen:
            seen.add(term)
            term = via[term]
        return term

    vacuous = [s for s in gained if cur[s] < org]
    sources = collections.Counter(source_of(s) for s in vacuous)
    print(
        f"\n  the {len(vacuous)} sub-organogenesis gains trace back to "
        f"{len(sources)} source terms:"
    )
    for src, n in sources.most_common(20):
        asserted = sorted(sb.get(src, ()), key=lambda o: -START_RANK[o])
        print(f"    {n:3d} downstream  {labels.get(src, src):<38} asserted={asserted}")

    print("\n  -- bound tightens --")
    for s in tightened:
        print(
            f"    {labels.get(s, s):<42} {tight_start[s]:<20} -> "
            f"{unrank[cur[s]]:<20} via {labels.get(via[s], via[s])}"
        )
    print("\n  -- bound acquired where there was none --")
    for s in gained:
        print(
            f"    {labels.get(s, s):<42} {'(none)':<20} -> "
            f"{unrank[cur[s]]:<20} via {labels.get(via[s], via[s])}"
        )

    print("\n== transient embryonic structures with a named successor ==")
    with_succ = sorted(closes & set(succ))
    print(f"ends by the embryonic period AND has a direct successor: {len(with_succ)}")
    print(f"  of those, exactly one successor: {sum(1 for s in with_succ if len(succ[s]) == 1)}")
    for s in with_succ[:12]:
        names = ", ".join(sorted(labels[x] for x in succ[s]))
        print(f"    {labels[s]} [ends by {tight_end[s]}] -> {names}")


if __name__ == "__main__":
    main()
