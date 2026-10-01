"""Ubergraph: structure, axioms and numbers. Six query shapes, nothing else.

Retrieval does not live here any more. What remains is what only a reasoned
triple store can answer: does this term subsume that one, what do several terms
have in common, what develops from what, and how specific is a term relative to
the rest of the ontology.

**Every method names its graph and none defaults.** Ubergraph exposes three and
the difference is invisible in a result set: taxon constraints and existence
edges both return *zero rows* from ``ontology`` and thousands from
``nonredundant``, and zero rows reads as "the ontology does not say this". That
mistake has been made twice here, the second time by someone who had already
written the warning down. A live test now asserts it.

    ONTOLOGY     asserted axioms, labels, definitions, annotations, xrefs
    NONREDUNDANT closure with redundant edges removed -- direct-ish relations
    REDUNDANT    full reasoner closure -- use for "is X under Y" tests

The other trap, same shape: literals. Xrefs are stored as ``xsd:string`` and
Ubergraph runs Blazegraph, which predates RDF 1.1 literal unification, so
``VALUES ?x { "EHDAA2:0000740" }`` matches nothing while the ``^^xsd:string``
form matches. Use :data:`XSD_STRING` whenever binding a literal.
"""

from __future__ import annotations

import json
from typing import Any

import httpx

from .cache import Cache
from .errors import OntomapError

ENDPOINT = "https://ubergraph.apps.renci.org/sparql"

ONTOLOGY = "http://reasoner.renci.org/ontology"
NONREDUNDANT = "http://reasoner.renci.org/nonredundant"
REDUNDANT = "http://reasoner.renci.org/redundant"

OBO = "http://purl.obolibrary.org/obo/"
XSD_STRING = "^^<http://www.w3.org/2001/XMLSchema#string>"

SUBCLASS_OF = "http://www.w3.org/2000/01/rdf-schema#subClassOf"
PART_OF = f"{OBO}BFO_0000050"
PRECEDED_BY = f"{OBO}BFO_0000062"
DEVELOPS_FROM = f"{OBO}RO_0002202"
DIRECTLY_DEVELOPS_FROM = f"{OBO}RO_0002207"
DEVELOPMENTAL_CONTRIBUTION_FROM = f"{OBO}RO_0002254"
ONLY_IN_TAXON = f"{OBO}RO_0002162"
NEVER_IN_TAXON = f"{OBO}RO_0002161"
EXISTENCE_STARTS_DURING_OR_AFTER = f"{OBO}RO_0002496"
EXISTENCE_ENDS_DURING_OR_BEFORE = f"{OBO}RO_0002497"

DEFINITION = f"{OBO}IAO_0000115"
HAS_DBXREF = "http://www.geneontology.org/formats/oboInOwl#hasDbXref"
HAS_EXACT_SYNONYM = "http://www.geneontology.org/formats/oboInOwl#hasExactSynonym"
HAS_RELATED_SYNONYM = "http://www.geneontology.org/formats/oboInOwl#hasRelatedSynonym"
HAS_NARROW_SYNONYM = "http://www.geneontology.org/formats/oboInOwl#hasNarrowSynonym"
HAS_BROAD_SYNONYM = "http://www.geneontology.org/formats/oboInOwl#hasBroadSynonym"
IN_SUBSET = "http://www.geneontology.org/formats/oboInOwl#inSubset"
RDFS_LABEL = "http://www.w3.org/2000/01/rdf-schema#label"
RDFS_COMMENT = "http://www.w3.org/2000/01/rdf-schema#comment"
DEPRECATED = "http://www.w3.org/2002/07/owl#deprecated"

# Precomputed per term. A better specificity ranking than graph depth, which
# prefers `subdivision of oviduct` over `oviduct`. It is only ever a tie-break:
# ranking by it with no coverage floor surfaces terms that are an ancestor of
# exactly one input (`skin` -> `inguinal part of abdomen`, 1/20, ic 77.4).
INFORMATION_CONTENT = "http://reasoner.renci.org/vocab/normalizedInformationContent"

SYNONYM_SCOPES = {
    HAS_EXACT_SYNONYM: "exact",
    HAS_RELATED_SYNONYM: "related",
    HAS_NARROW_SYNONYM: "narrow",
    HAS_BROAD_SYNONYM: "broad",
}
ALL_SCOPES = ("exact", "related", "narrow", "broad")

CONTAINMENT = (PART_OF,)
CLASSIFICATION = (SUBCLASS_OF,)
CONTAINMENT_AND_CLASSIFICATION = (SUBCLASS_OF, PART_OF)


def curie(term: str) -> str:
    """``http://...UBERON_0002107`` -> ``UBERON:0002107``. Non-OBO IRIs pass through."""
    if term.startswith(OBO):
        return term[len(OBO) :].replace("_", ":", 1)
    return term


def iri(term: str) -> str:
    """``UBERON:0002107`` -> the full IRI. An IRI passes through unchanged."""
    if term.startswith("http"):
        return term
    return OBO + term.replace(":", "_", 1)


class Ubergraph:
    def __init__(
        self,
        *,
        endpoint: str = ENDPOINT,
        cache: Cache | None = None,
        timeout: float = 120.0,
        client: httpx.Client | None = None,
    ):
        self.endpoint = endpoint
        self.cache = cache if cache is not None else Cache()
        self.timeout = timeout
        self._client = client

    # -- transport -----------------------------------------------------

    def query(self, sparql: str) -> list[dict[str, Any]]:
        cached = self.cache.get("ubergraph", sparql)
        if cached is not None:
            return cached
        client = self._client or httpx.Client(timeout=self.timeout)
        try:
            response = client.post(
                self.endpoint,
                data={"query": sparql},
                headers={"Accept": "application/sparql-results+json"},
            )
        finally:
            if self._client is None:
                client.close()
        if response.status_code != 200:
            raise OntomapError(
                f"Ubergraph returned {response.status_code}. A 500 here is usually a "
                "query the store timed out on -- bind what you can rather than "
                "retrying; an unbound object on a common predicate is a full scan."
            )
        try:
            payload = response.json()
        except json.JSONDecodeError as exc:  # a Java stack trace, in practice
            raise OntomapError(f"Ubergraph did not return JSON: {response.text[:200]}") from exc
        rows = [
            {k: v["value"] for k, v in binding.items()}
            for binding in payload["results"]["bindings"]
        ]
        self.cache.put("ubergraph", sparql, rows)
        return rows

    @staticmethod
    def _values(variable: str, terms: list[str]) -> str:
        return f"VALUES ?{variable} {{ {' '.join(f'<{iri(t)}>' for t in terms)} }}"

    @staticmethod
    def _prefix_filter(variable: str, prefix: str | None) -> str:
        """Filter by IRI, the only thing that actually says which ontology a term is from.

        Asking a search API for ``ontology=uberon`` also returns the CL and GO
        terms UBERON imports: they carry UBERON's name and their own id, which is
        how a cell type once reached a tissue field. Here the namespace claim and
        the identifier cannot disagree, because there is only the identifier.
        """
        return (
            f'FILTER(STRSTARTS(STR(?{variable}), "{OBO}{prefix}_"))' if prefix else ""
        )

    # -- Q1: strings -> terms, by exact string -------------------------

    @staticmethod
    def _case_variants(text: str) -> set[str]:
        """The spellings a label or synonym plausibly has, for a bound lookup.

        Binding the literal is what makes this query usable: matching with
        ``FILTER(LCASE(STR(?o)) = ?needle)`` leaves the object unbound and
        scans every label and synonym in the store -- 90 s for nine strings,
        against 2.3 s bound. Case-insensitivity has to come from enumerating
        spellings instead, which is fine because ontology labels are not
        arbitrarily cased.
        """
        return {text, text.lower(), text.upper(), text.capitalize(), text.title()}

    def terms_for_strings(
        self, strings: list[str], *, prefix: str, scopes: tuple[str, ...] = ALL_SCOPES
    ) -> dict[str, list[dict[str, Any]]]:
        """Every term whose label or synonym equals one of these strings.

        One query for the whole run. The **synonym scope is returned** because
        it decides what may be done with the hit: a unique exact label or exact
        synonym can be assigned, while ``related``, ``narrow`` and ``broad`` are
        evidence for a judge and nothing more.

        This is the highest-precision channel and it beats ranked search on
        recall for short strings, which is the opposite of what you would
        guess: `skin` -> `skin of body` (related), `Muscle` -> `muscle organ`
        (broad), `Adrenal` -> `adrenal gland` (related) are invisible to search
        at any depth and all one lookup away.

        Literals carry ``xsd:string``: Ubergraph runs Blazegraph, which predates
        RDF 1.1 literal unification, so an untyped literal matches nothing.
        """
        wanted = {s.strip().lower() for s in strings if s and s.strip()}
        if not wanted:
            return {}
        predicates = {RDFS_LABEL: "label"}
        predicates.update({p: s for p, s in SYNONYM_SCOPES.items() if s in scopes})
        forms = sorted({v for s in wanted for v in self._case_variants(s)})
        literals = " ".join(f"{json.dumps(f)}{XSD_STRING}" for f in forms)
        rows = self.query(f"""
SELECT ?s ?p ?o ?label WHERE {{
  VALUES ?o {{ {literals} }}
  VALUES ?p {{ {' '.join(f'<{p}>' for p in predicates)} }}
  GRAPH <{ONTOLOGY}> {{ ?s ?p ?o . ?s <{RDFS_LABEL}> ?label }}
  {self._prefix_filter("s", prefix)}
}}""")
        out: dict[str, list[dict[str, Any]]] = {s: [] for s in wanted}
        for row in rows:
            key = row["o"].strip().lower()
            if key not in out:
                continue
            out[key].append(
                {
                    "id": curie(row["s"]),
                    "label": row["label"],
                    "matched_on": row["o"],
                    "via": predicates[row["p"]],
                    "channel": "exact_lookup",
                }
            )
        return out

    # -- Q2: terms -> annotations --------------------------------------

    def annotations(self, ids: list[str]) -> dict[str, dict[str, Any]]:
        """Everything a dossier needs about a term, batched into one query.

        Definition and comment settle most judgement calls -- far more often
        than the label -- so they are fetched with it rather than on demand.
        """
        if not ids:
            return {}
        rows = self.query(f"""
SELECT ?s ?p ?o WHERE {{
  {self._values("s", ids)}
  GRAPH <{ONTOLOGY}> {{ ?s ?p ?o }}
  VALUES ?p {{ <{RDFS_LABEL}> <{DEFINITION}> <{RDFS_COMMENT}> <{HAS_DBXREF}>
              <{IN_SUBSET}> <{DEPRECATED}> <{INFORMATION_CONTENT}>
              <{HAS_EXACT_SYNONYM}> <{HAS_RELATED_SYNONYM}>
              <{HAS_NARROW_SYNONYM}> <{HAS_BROAD_SYNONYM}> }}
}}""")
        out: dict[str, dict[str, Any]] = {}
        for row in rows:
            term = out.setdefault(
                curie(row["s"]),
                {"id": curie(row["s"]), "label": None, "definition": None, "comment": None,
                 "xrefs": [], "subsets": [], "synonyms": [], "deprecated": False,
                 "information_content": None},
            )
            predicate, value = row["p"], row["o"]
            if predicate == RDFS_LABEL:
                term["label"] = value
            elif predicate == DEFINITION:
                term["definition"] = value
            elif predicate == RDFS_COMMENT:
                term["comment"] = value
            elif predicate == HAS_DBXREF:
                term["xrefs"].append(value)
            elif predicate == IN_SUBSET:
                term["subsets"].append(value.rsplit("#", 1)[-1])
            elif predicate == DEPRECATED:
                term["deprecated"] = value.lower() == "true"
            elif predicate == INFORMATION_CONTENT:
                term["information_content"] = float(value)
            elif predicate in SYNONYM_SCOPES:
                term["synonyms"].append({"value": value, "scope": SYNONYM_SCOPES[predicate]})
        return out

    def labels(self, ids: list[str]) -> dict[str, str]:
        return {k: v["label"] for k, v in self.annotations(ids).items() if v["label"]}

    def xrefs(self, ids: list[str], *, source: str) -> dict[str, list[str]]:
        """Cross-references to another resource, e.g. ``source="EHDAA2"``."""
        return {
            term_id: [x for x in term["xrefs"] if x.startswith(f"{source}:")]
            for term_id, term in self.annotations(ids).items()
        }

    # -- Q3: terms -> closure ------------------------------------------

    def closure(
        self,
        ids: list[str],
        *,
        via: tuple[str, ...],
        graph: str,
        up: bool = True,
        prefix: str | None = None,
    ) -> dict[str, set[str]]:
        """Ancestors (``up``) or descendants, batched.

        ``via`` is the whole argument, not a detail. ``CONTAINMENT`` answers
        "where did this sample come from"; ``CLASSIFICATION`` answers "what kind
        of thing is it". They disagree in ways that decide answers: for (uterus,
        cervix, vagina) the combined closure offers `subdivision of oviduct`,
        a grouping class reached only by is_a, while containment alone gives
        `oviduct`.
        """
        if not ids:
            return {}
        subject, obj = ("s", "o") if up else ("o", "s")
        rows = self.query(f"""
SELECT ?s ?o WHERE {{
  {self._values(subject, ids)}
  VALUES ?rel {{ {' '.join(f'<{v}>' for v in via)} }}
  GRAPH <{graph}> {{ ?s ?rel ?o }}
  {self._prefix_filter(obj, prefix)}
}}""")
        out: dict[str, set[str]] = {curie(iri(i)): set() for i in ids}
        for row in rows:
            out.setdefault(curie(row[subject]), set()).add(curie(row[obj]))
        return out

    def is_ancestor_of(
        self,
        pairs: list[tuple[str, str]],
        *,
        via: tuple[str, ...] = CONTAINMENT_AND_CLASSIFICATION,
    ) -> dict[tuple[str, str], bool]:
        """For each (candidate, exemplar), does the subsumption actually hold?

        The anti-laundering gate. It earns its keep on plausible-but-unasserted
        pairs: UBERON does not put liver under `viscus`, though it does put
        pancreas there, so the term was defensible and the exemplar was wrong.
        """
        if not pairs:
            return {}
        ancestors = self.closure(
            sorted({e for _, e in pairs}), via=via, graph=REDUNDANT
        )
        return {(c, e): c in ancestors.get(e, set()) for c, e in pairs}

    # -- Q4: grouped terms -> shared ancestors with coverage -----------

    def shared_ancestors(
        self,
        groups: dict[str, list[str]],
        *,
        via: tuple[str, ...] = CONTAINMENT,
        prefix: str | None = "UBERON",
        min_coverage: float = 0.0,
    ) -> dict[str, list[dict[str, Any]]]:
        """Ancestors of each group's members, with how many members each covers.

        One query for every group in the run: ``VALUES (?grp ?m)`` binds a group
        label per term, so 6 groups over 114 terms came back in 1.5 s.

        **The threshold is a fraction of a per-group denominator that SPARQL's
        ``HAVING`` cannot see**, so it is applied here rather than in the query.
        Pass ``min_coverage`` anyway: twenty search hits in a large ontology
        share thousands of ancestors, and annotating all of them to then
        discard most is where the time goes. The counts returned are unaffected.

        One shape, two jobs: at full coverage it is composite roll-up, below
        that it is generalising over a set of search hits.
        """
        pairs = " ".join(
            f'({json.dumps(name)} <{iri(m)}>)' for name, members in groups.items() for m in members
        )
        if not pairs.strip():
            return {}
        rows = self.query(f"""
SELECT ?grp ?anc (COUNT(DISTINCT ?m) AS ?n) WHERE {{
  VALUES (?grp ?m) {{ {pairs} }}
  VALUES ?rel {{ {' '.join(f'<{v}>' for v in via)} }}
  GRAPH <{REDUNDANT}> {{ ?m ?rel ?anc }}
  {self._prefix_filter("anc", prefix)}
}} GROUP BY ?grp ?anc""")
        sizes = {name: len(set(members)) for name, members in groups.items()}
        kept = [
            r for r in rows
            if sizes.get(r["grp"]) and int(r["n"]) / sizes[r["grp"]] >= min_coverage
        ]
        found = sorted({curie(r["anc"]) for r in kept})
        detail = self.annotations(found) if found else {}
        out: dict[str, list[dict[str, Any]]] = {name: [] for name in groups}
        for row in kept:
            term_id = curie(row["anc"])
            info = detail.get(term_id, {})
            size = sizes[row["grp"]]
            out[row["grp"]].append(
                {
                    "id": term_id,
                    "label": info.get("label"),
                    "definition": info.get("definition"),
                    "covers": int(row["n"]),
                    "of": size,
                    "coverage": int(row["n"]) / size if size else 0.0,
                    "information_content": info.get("information_content"),
                }
            )
        for candidates in out.values():
            candidates.sort(
                key=lambda t: (t["coverage"], t["information_content"] or 0.0), reverse=True
            )
        return out

    # -- Q5: terms -> typed relation edges -----------------------------

    def relations(
        self,
        ids: list[str],
        *,
        predicates: dict[str, str],
        graph: str = NONREDUNDANT,
        prefix: str | None = None,
    ) -> dict[str, list[dict[str, str]]]:
        """Typed edges, with the predicate returned and never merged.

        Merging matters: ``has developmental contribution from`` reaches germ
        layers constantly, and a germ layer is an upstream source rather than
        anything a dissection yields. Some per-relation REST endpoints return
        the same merged set whichever relation you name, which is why this goes
        through SPARQL where the predicate is the query.
        """
        if not ids:
            return {}
        rows = self.query(f"""
SELECT ?s ?rel ?o WHERE {{
  {self._values("s", ids)}
  VALUES ?rel {{ {' '.join(f'<{p}>' for p in predicates)} }}
  GRAPH <{graph}> {{ ?s ?rel ?o }}
  {self._prefix_filter("o", prefix)}
}}""")
        targets = sorted({curie(r["o"]) for r in rows})
        names = self.labels(targets) if targets else {}
        out: dict[str, list[dict[str, str]]] = {curie(iri(i)): [] for i in ids}
        for row in rows:
            out.setdefault(curie(row["s"]), []).append(
                {
                    "id": curie(row["o"]),
                    "label": names.get(curie(row["o"])),
                    "relation": predicates[row["rel"]],
                }
            )
        return out

    # -- Q6: the stage table, once -------------------------------------

    def stage_terms(self, *, prefix: str = "HsapDv") -> dict[str, dict[str, Any]]:
        """Every stage term with its label, synonyms, day window and subsets.

        260 terms in one query. Day-window containment is then arithmetic over a
        small table rather than a query per lookup.
        """
        rows = self.query(f"""
SELECT ?s ?p ?o WHERE {{
  GRAPH <{ONTOLOGY}> {{ ?s ?p ?o }}
  VALUES ?p {{ <{RDFS_LABEL}> <{HAS_EXACT_SYNONYM}> <{IN_SUBSET}> <{DEFINITION}>
              <{OBO}hsapdv#start_dpf> <{OBO}hsapdv#end_dpf> }}
  FILTER(STRSTARTS(STR(?s), "{OBO}{prefix}_"))
}}""")
        out: dict[str, dict[str, Any]] = {}
        for row in rows:
            term = out.setdefault(
                curie(row["s"]),
                {"label": None, "definition": None, "synonyms": [],
                 "start_dpf": None, "end_dpf": None, "granular": False},
            )
            predicate, value = row["p"], row["o"]
            if predicate == RDFS_LABEL:
                term["label"] = value
            elif predicate == DEFINITION:
                term["definition"] = value
            elif predicate == HAS_EXACT_SYNONYM:
                term["synonyms"].append(value)
            elif predicate.endswith("start_dpf"):
                term["start_dpf"] = float(value)
            elif predicate.endswith("end_dpf"):
                term["end_dpf"] = float(value)
            elif predicate == IN_SUBSET and value.endswith("granular_stage"):
                term["granular"] = True
        return out
