"""Offline doubles. No test in this suite touches the network.

The fake Ubergraph implements the six query shapes rather than the pipeline's
own vocabulary, so the real `Retriever` and the real channel-merging logic run
on top of it. Faking the retriever instead would leave the part most worth
testing untested.

The vendored HsapDv table is real data shipped in the package, so stage tests
run against genuine ontology content with no service.
"""

from __future__ import annotations

from ontomap.ols import Ols  # noqa: F401  (imported so doubles stay in step)
from ontomap.retrieval import Retriever
from ontomap.ubergraph import SYNONYM_SCOPES  # noqa: F401


class FakeUbergraph:
    """Answers the six shapes from fixed tables. Unknown input answers empty."""

    def __init__(
        self,
        *,
        strings: list[tuple[str, str, str]] | None = None,
        closures: dict[str, set[str]] | None = None,
        descendants: dict[str, set[str]] | None = None,
        labels: dict[str, str] | None = None,
        shared: dict[str, list[dict]] | None = None,
        relations: dict[str, list[dict]] | None = None,
        xrefs: dict[str, list[str]] | None = None,
        annotations: dict[str, dict] | None = None,
    ):
        # (term_id, text, via) where via is "label" or a synonym scope
        self._strings = strings or []
        self._closures = closures or {}
        self._descendants = descendants or {}
        self._labels = dict(labels or {})
        for term_id, text, via in self._strings:
            if via == "label":
                self._labels.setdefault(term_id, text)
        self._shared = shared or {}
        self._relations = relations or {}
        self._xrefs = xrefs or {}
        self._annotations = annotations or {}

    # Q1
    def terms_for_strings(self, strings, *, prefix, scopes=None):
        wanted = {s.strip().lower() for s in strings if s and s.strip()}
        out = {s: [] for s in wanted}
        for term_id, text, via in self._strings:
            key = text.lower()
            if key in wanted and (via == "label" or scopes is None or via in scopes):
                out[key].append(
                    {"id": term_id, "label": self._labels.get(term_id),
                     "matched_on": text, "via": via, "channel": "exact_lookup"}
                )
        return out

    # Q2
    def annotations(self, ids):
        return {
            i: self._annotations.get(
                i,
                {"id": i, "label": self._labels.get(i), "definition": None, "comment": None,
                 "xrefs": self._xrefs.get(i, []), "subsets": [], "synonyms": [],
                 "deprecated": False, "information_content": None},
            )
            for i in ids
        }

    def labels(self, ids):
        return {i: self._labels[i] for i in ids if i in self._labels}

    def xrefs(self, ids, *, source):
        return {i: [x for x in self._xrefs.get(i, []) if x.startswith(f"{source}:")] for i in ids}

    # Q3
    def closure(self, ids, *, via, graph, up=True, prefix=None):
        table = self._closures if up else self._descendants
        return {i: set(table.get(i, set())) for i in ids}

    def is_ancestor_of(self, pairs, *, via=None):
        return {(c, e): c in self._closures.get(e, set()) for c, e in pairs}

    # Q4
    def shared_ancestors(self, groups, *, via=None, prefix=None, min_coverage=0.0):
        return {name: list(self._shared.get(name, [])) for name in groups}

    # Q5
    def relations(self, ids, *, predicates, graph=None, prefix=None):
        return {i: list(self._relations.get(i, [])) for i in ids}

    # Q6
    def stage_terms(self, *, prefix="HsapDv"):
        return {}

    def query(self, sparql):
        return []


EHDAA2_AXIOMS = {
    "EHDAA2:0000997": {
        "_label": ["liver"],
        "RO:0002496": ["HsapDv:0000019"],        # starts at Carnegie 12, 26 dpf
        "RO:0002202": ["EHDAA2:0000740", "EHDAA2:0001831"],
    },
    "EHDAA2:0001829": {
        "_label": ["septum transversum"],
        "RO:0002496": ["HsapDv:0000014"],
        "RO:0002497": ["HsapDv:0000024"],
    },
    "EHDAA2:0001844": {"_label": ["skin"], "RO:0002496": ["HsapDv:0000024"]},
    "EHDAA2:0000740": {"_label": ["hepatic diverticulum"]},
    "EHDAA2:0001831": {"_label": ["septum transversum mesenchyme"]},
}


class FakeOls:
    """class_axioms from a table; search from a per-query table, default empty."""

    def __init__(self, axioms: dict | None = None, results: dict | None = None):
        self.axioms = EHDAA2_AXIOMS if axioms is None else axioms
        self.results = results or {}
        self.calls: list[str] = []

    def class_axioms(self, term_id: str):
        self.calls.append(term_id)
        return self.axioms.get(term_id)

    def search(self, text, *, ontology, rows=10):
        return list(self.results.get(text.lower(), []))[:rows]


def retriever(graph, ols=None, *, prefix="UBERON", generalise=True) -> Retriever:
    return Retriever(graph, ols, prefix=prefix, ontology=prefix.lower(),
                     generalise=generalise)
