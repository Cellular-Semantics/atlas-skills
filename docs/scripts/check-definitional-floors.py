# /// script
# requires-python = ">=3.11"
# dependencies = ["httpx"]
# ///
"""Flag Uberon terms whose asserted `existence starts during or after` bound is
earlier than definition allows.

Three floors, each true by construction rather than by observation:

  G  a derivative of mesoderm / endoderm / ectoderm cannot start before
     gastrula stage, because gastrulation is what produces the germ layers;
  N  a derivative of somite / neural tube / neural crest cannot start before
     neurula stage, because those are products of neurulation;
  O  a structure named as a primordium, bud, placode, ridge, anlage or
     pre-cartilage/pre-muscle condensation cannot start before organogenesis
     stage, because the stage is defined by their appearance.

Membership for G and N is "is a subclass of the anchor, or develops from it
transitively". Membership for O is a label pattern, which is weaker evidence --
rows it alone contributes are marked so in the output.

This replaces an earlier, narrower derivation that only looked at terms which
spoiled a downstream bound, and so missed terms whose own axiom is wrong but
which have no unbounded descendants (`connecting stalk`, `umbilical cord`).

Usage:  uv run docs/scripts/check-definitional-floors.py [--tsv]
"""

from __future__ import annotations

import collections
import re
import sys
import time

import httpx

ENDPOINT = "https://ubergraph.apps.renci.org/sparql"
OBO = "http://purl.obolibrary.org/obo/"
NONRED = "http://reasoner.renci.org/nonredundant"
REDUNDANT = "http://reasoner.renci.org/redundant"
STARTS_AFTER = "RO_0002496"
DEVELOPS_FROM = "RO_0002202"
LIFE_CYCLE_STAGE = "UBERON_0000105"

STAGE_ORDER = [
    "zygote stage", "cleavage stage", "2 cell stage", "4 cell stage", "8 cell stage",
    "blastula stage", "gastrula stage", "neurula stage", "organogenesis stage",
    "pharyngula stage", "late embryonic stage", "embryo stage", "post-embryonic stage",
    "larval stage", "pupal stage", "nursing stage", "fully formed stage",
    "sexually immature stage", "neonate stage", "infant stage", "juvenile stage",
    "post-juvenile adult stage", "prime adult stage", "late adult stage", "death stage",
]
RANK = {s: float(i) for i, s in enumerate(STAGE_ORDER)}
RANK["embryo stage"] = -1.0   # subsumes the embryonic sub-stages: weakest start bound
RANK["life cycle"] = -2.0
RANK["life cycle stage"] = -3.0
VACUOUS_TARGETS = {"life cycle", "life cycle stage"}
for _taxon_larval in (
    "amphibian larval stage", "echinopluteus larval stage",
    "nematode larval stage", "tadpole stage",
):
    RANK[_taxon_larval] = RANK["larval stage"]
UNRANK = {v: k for k, v in RANK.items()}

GASTRULA = RANK["gastrula stage"]
NEURULA = RANK["neurula stage"]
ORGANOGENESIS = RANK["organogenesis stage"]

# Anchor on the `-derived structure` classes, not on the germ layers themselves.
# `lateral plate mesoderm` is NOT a subclass of `mesoderm`; it is a subclass of
# `mesoderm-derived structure`. Anchoring on `mesoderm` reaches 72 terms and
# misses almost every derivative.
ANCHORS = {
    # the germ layers themselves...
    "UBERON_0000926": ("G", GASTRULA),  # mesoderm
    "UBERON_0000925": ("G", GASTRULA),  # endoderm
    "UBERON_0000924": ("G", GASTRULA),  # ectoderm
    # ...and the `-derived structure` groupings, which are a largely disjoint
    # population. `lateral plate mesoderm` is under `mesoderm-derived structure`
    # but NOT under `mesoderm`; `intermediate mesoderm` is the other way round.
    # Neither anchor family subsumes the other, so both are needed.
    "UBERON_0004120": ("G", GASTRULA),  # mesoderm-derived structure
    "UBERON_0004121": ("G", GASTRULA),  # ectoderm-derived structure
    "UBERON_0004119": ("G", GASTRULA),  # endoderm-derived structure
    "UBERON_0000077": ("G", GASTRULA),  # mixed endoderm/mesoderm-derived structure
    "UBERON_0000078": ("G", GASTRULA),  # mixed ectoderm/mesoderm/endoderm-derived
    "UBERON_0002342": ("N", NEURULA),   # neural crest
    "UBERON_0010313": ("N", NEURULA),   # neural crest-derived structure
    "UBERON_0002329": ("N", NEURULA),   # somite
    "UBERON_0001049": ("N", NEURULA),   # neural tube
}

# Names that denote a structure of organogenesis. Only words that are reliably
# developmental: an earlier version also matched ridge / groove / plate / cord /
# vesicle / pouch, which pulled in `supraorbital ridge`, `trochlear groove of
# talus`, `nail plate` and `taste bud` -- mature structures whose names merely
# contain the word. The floors happened to be right for most of them, but on a
# rationale a curator would rightly reject, so the words are gone.
#
# This is weaker evidence than G or N: it reads a name, not an axiom. Rows
# carried by O alone are marked in the output.
ORGANOGENESIS_NAMES = re.compile(
    r"\b(primordium|primordia|anlage|rudiment|placode)\b"
    r"|\bbud\b"
    r"|pre-cartilage condensation|pre-muscle mass|cartilaginous condensation",
    re.I,
)
ORGANOGENESIS_EXCLUDE = re.compile(r"taste bud", re.I)


def query(sparql: str, retries: int = 4) -> list[dict[str, str]]:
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
        return [
            {k: v["value"].removeprefix(OBO) for k, v in row.items()}
            for row in r.json()["results"]["bindings"]
        ]
    raise AssertionError("unreachable")


def stage_bounds(predicate: str, graph: str) -> tuple[dict[str, set[str]], dict[str, str]]:
    """Existence bounds against life cycle stage classes, from one named graph.

    `nonredundant` gives what Uberon asserts directly on the term.
    `redundant` gives what it entails -- and the difference is large, because
    a bound on a class constrains every subclass: if no `cartilage element`
    exists before organogenesis then no `arytenoid cartilage` does either.
    Ubergraph has already materialised that. 14613 terms carry an inferred
    start bound against 4521 asserted, and 14875 an inferred end bound against
    1926. The inference is sound in the obvious direction and measurably so:
    no inferred start is earlier than the term's asserted start, and no
    inferred end is later than its asserted end, across all 4521 and 1926.
    """
    rows = query(f"""
        PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
        SELECT ?s ?sl ?ol WHERE {{
          GRAPH <{graph}> {{ ?s <{OBO}{predicate}> ?o . }}
          ?o rdfs:subClassOf* <{OBO}{LIFE_CYCLE_STAGE}> .
          ?o rdfs:label ?ol . ?s rdfs:label ?sl .
          FILTER(STRSTARTS(STR(?s), "{OBO}UBERON_"))
        }}
    """)
    bounds: dict[str, set[str]] = collections.defaultdict(set)
    labels = {}
    for row in rows:
        # `life cycle` and `life cycle stage` are the roots of the stage
        # hierarchy. The redundant closure generalises targets all the way up,
        # so they appear on almost everything and carry no information at all;
        # counting them as coverage inflates it badly.
        if row["ol"] in RANK and row["ol"] not in VACUOUS_TARGETS:
            bounds[row["s"]].add(row["ol"])
            labels[row["s"]] = row["sl"]
    return bounds, labels


def start_bounds(graph: str = REDUNDANT) -> tuple[dict[str, set[str]], dict[str, str]]:
    return stage_bounds(STARTS_AFTER, graph)


def develops_from_edges() -> tuple[list[tuple[str, str]], dict[str, str]]:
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


def inferred_members_of(anchor: str) -> set[str]:
    """Terms that are subclasses of the anchor OR develop from it, taken from
    Ubergraph's `redundant` graph.

    The redundant graph holds the reasoned closure: transitive `develops_from`,
    the subsumption ancestors of every relation target, and Uberon's property
    chains (so a part of something mesoderm-derived is itself reached). That is
    noise for reading a term's direct parent, but it is exactly what is wanted
    here -- membership in "descends from mesoderm" is a closure question, and
    Ubergraph has already computed it. 115984 Uberon-to-Uberon `develops_from`
    edges, against 1333 asserted.

    Soundness: every extra edge still says the term descends from the anchor, so
    the floor it licenses holds. Spot-checked against `somite`, whose 1093
    members are skeletal muscle, vertebrae and dermal bone, with no brain,
    liver, lung or kidney.
    """
    rows = query(f"""
        PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
        SELECT DISTINCT ?d WHERE {{
          {{ ?d rdfs:subClassOf* <{OBO}{anchor}> }}
          UNION
          {{ GRAPH <http://reasoner.renci.org/redundant> {{
               ?d <{OBO}{DEVELOPS_FROM}> <{OBO}{anchor}> . }} }}
          FILTER(STRSTARTS(STR(?d), "{OBO}UBERON_"))
        }}
    """)
    return {r["d"] for r in rows}


def subclasses_of(anchor: str) -> set[str]:
    rows = query(f"""
        PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
        SELECT ?d WHERE {{
          ?d rdfs:subClassOf* <{OBO}{anchor}> .
          FILTER(STRSTARTS(STR(?d), "{OBO}UBERON_"))
        }}
    """)
    return {r["d"] for r in rows}


def main() -> None:
    as_tsv = "--tsv" in sys.argv

    bounds, labels = start_bounds()  # inferred: what Uberon entails, not just asserts
    asserted_raw, _ = start_bounds(NONRED)  # what the term itself says
    asserted_own = {s: max(v, key=lambda o: RANK[o]) for s, v in asserted_raw.items()}
    edges, more_labels = develops_from_edges()
    labels = more_labels | labels
    tightest = {s: max(v, key=lambda o: RANK[o]) for s, v in bounds.items()}

    successors: dict[str, set[str]] = collections.defaultdict(set)
    for s, o in edges:
        successors[o].add(s)

    # floor[term] = the latest floor any rule imposes, plus which rule imposed it
    floor: dict[str, float] = {}
    rule_of: dict[str, str] = {}

    def impose(term: str, value: float, rule: str) -> None:
        if value > floor.get(term, -99.0):
            floor[term] = value
            rule_of[term] = rule

    use_redundant = "--asserted-only" not in sys.argv
    for anchor, (rule, value) in ANCHORS.items():
        if use_redundant:
            seen = inferred_members_of(anchor)
        else:
            # asserted route: anchor subclasses, spread over asserted edges only
            seed = subclasses_of(anchor)
            frontier, seen = list(seed), set(seed)
            while frontier:
                node = frontier.pop()
                for nxt in successors.get(node, ()):
                    if nxt not in seen:
                        seen.add(nxt)
                        frontier.append(nxt)
        for term in seen - {anchor}:
            impose(term, value, rule)
        print(f"  anchor {labels.get(anchor, anchor)}: {len(seen)} terms", file=sys.stderr)

    for term, label in labels.items():
        if ORGANOGENESIS_NAMES.search(label) and not ORGANOGENESIS_EXCLUDE.search(label):
            impose(term, ORGANOGENESIS, "O")

    violations = [
        t for t in tightest
        if t in floor and RANK[tightest[t]] < floor[t]
    ]

    def reach(term: str) -> int:
        seen = {term}
        stack = [term]
        while stack:
            node = stack.pop()
            for nxt in successors.get(node, ()):
                if nxt not in seen:
                    seen.add(nxt)
                    stack.append(nxt)
        return len(seen) - 1

    violations.sort(key=lambda t: (rule_of[t], -reach(t), labels.get(t, t)))

    if as_tsv:
        print(
            "id\tlabel\trule\tevidence\tstart_asserted\tstart_inferred"
            "\tproposed_floor\tdefect_site\tverdict\tblast_radius"
        )
        for t in violations:
            verdict = "vacuous" if RANK[tightest[t]] <= 0 else "wrong"
            # G and N follow from the term's own classification or develops_from
            # closure; O follows from its label, which is weaker.
            evidence = "name" if rule_of[t] == "O" else "axiom"
            # Where is the fix? If the term asserts its own bound and that bound
            # is below the floor, the axiom on THIS term is wrong. If it asserts
            # nothing, the floor is unmet because no ancestor asserts anything
            # late enough -- an absence, and the fix belongs further up.
            own = asserted_own.get(t)
            site = "own_axiom" if own and RANK[own] < floor[t] else "inherited_gap"
            print(
                f"{t}\t{labels.get(t, t)}\t{rule_of[t]}\t{evidence}\t{own or ''}\t"
                f"{tightest[t]}\t{UNRANK[floor[t]]}\t{site}\t{verdict}\t{reach(t)}"
            )
        return

    print(f"\nterms with a definitional floor: {len(floor)}")
    print(f"terms with an asserted start bound: {len(tightest)}")
    both = sum(1 for t in tightest if t in floor)
    print(f"  with both: {both}")
    print(f"  asserted bound EARLIER than the floor: {len(violations)}\n")
    by_rule = collections.Counter(rule_of[t] for t in violations)
    print(f"by rule: {dict(by_rule)}")
    for t in violations:
        print(
            f"  [{rule_of[t]}] {labels.get(t, t):<44} {tightest[t]:<18} "
            f"-> {UNRANK[floor[t]]:<20} (reach {reach(t)})"
        )


if __name__ == "__main__":
    main()
