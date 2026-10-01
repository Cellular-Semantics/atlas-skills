"""Human stage windows for UBERON anatomy, read from EHDAA2 through OLS4.

The chain, which closes completely:

    UBERON --hasDbXref--> EHDAA2 --starts_at/ends_at--> HsapDv --dpf--> a day

1,835 UBERON terms carry an ``EHDAA2:`` xref; 2,444 of 2,459 EHDAA2 terms are
staged, every one of them onto a HsapDv term; and HsapDv terms carry day
windows. So the same day value that resolved the stage field can be tested
against the anatomy, which is the strongest form of "the tissue term depends on
the other fields" available.

Most terms give a **lower bound only** -- 1,058 of 2,444 have both ends. That is
the useful direction anyway: a lower bound refutes a precursor as too late for an
early sample, and refutation is what stops a wrong assignment.

**Why OLS4 and not Ubergraph.** EHDAA2 is not loaded in Ubergraph; its IRIs
appear there only as dangling objects of ``hsapdv#has_stage_marker``, with no
labels and no axioms. OLS4 has it (2,729 classes) and exposes the relations we
need under ``relatedTo``. The obo-format relation names map onto RO:

    starts_at      ->  RO:0002496  existence starts during or after
    ends_at        ->  RO:0002497  existence ends during or before
    develops_from  ->  RO:0002202

Those are the same predicates UBERON uses for its own existence bounds, where
they point at coarse cross-species stage terms. Here they point at HsapDv, which
is what makes this route human and precise -- the predicate is the same, the
source ontology is what makes it worth reading.

OLS4's bulk ``/classes`` listing omits ``relatedTo``, so the relations cannot be
paged out; it is one request per term. Affordable because only the EHDAA2 terms
reached by xref from the anatomy in play are ever fetched -- tens per atlas, and
cached on disk like every other response.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .ols import Ols
from .stage import stage_table
from .ubergraph import Ubergraph

STARTS_AT = "RO:0002496"
ENDS_AT = "RO:0002497"
DEVELOPS_FROM = "RO:0002202"


@dataclass
class Window:
    """When a structure exists, in days post-fertilization. Either end may be open."""

    uberon_id: str
    ehdaa2_id: str
    ehdaa2_name: str | None
    starts_at: str | None          # HsapDv term id
    starts_at_label: str | None
    ends_at: str | None
    ends_at_label: str | None
    start_dpf: float | None
    end_dpf: float | None

    def covers(self, day_start: float, day_end: float | None = None) -> bool | None:
        """Does this structure exist across the sample's days?

        Returns ``None`` when the window is too open to say, and that is not the
        same as ``False``. Absence of a bound is absence of evidence; treating it
        as a negative would reject correct precursors for every term EHDAA2 never
        closed, which is most of them.
        """
        end = day_start if day_end is None else day_end
        if self.start_dpf is not None and end < self.start_dpf:
            return False        # the sample predates the structure
        if self.end_dpf is not None and day_start > self.end_dpf:
            return False        # the structure is gone by then
        if self.start_dpf is None and self.end_dpf is None:
            return None
        return True

    def to_dict(self) -> dict[str, Any]:
        return {
            "uberon_id": self.uberon_id,
            "ehdaa2_id": self.ehdaa2_id,
            "ehdaa2_name": self.ehdaa2_name,
            "starts_at": self.starts_at,
            "starts_at_label": self.starts_at_label,
            "ends_at": self.ends_at,
            "ends_at_label": self.ends_at_label,
            "start_dpf": self.start_dpf,
            "end_dpf": self.end_dpf,
            "source": "ehdaa2 via OLS4",
        }


def _first(axioms: dict[str, list[str]], predicate: str, prefix: str) -> str | None:
    for value in axioms.get(predicate, []):
        if value.startswith(prefix):
            return value
    return None


def _dpf(hsapdv_id: str | None, which: str) -> float | None:
    if not hsapdv_id:
        return None
    return stage_table().get(hsapdv_id, {}).get(which)


def _label(hsapdv_id: str | None) -> str | None:
    if not hsapdv_id:
        return None
    return stage_table().get(hsapdv_id, {}).get("label")


def windows(
    uberon_ids: list[str], ubergraph: Ubergraph, ols: Ols
) -> dict[str, list[Window]]:
    """Stage windows for UBERON terms, via their EHDAA2 xrefs.

    A UBERON term may carry several EHDAA2 xrefs; all are returned rather than
    one picked, because disagreement between them is worth seeing.
    """
    if not uberon_ids:
        return {}
    xrefs = ubergraph.xrefs(uberon_ids, source="EHDAA2")
    out: dict[str, list[Window]] = {}
    for uberon_id, refs in xrefs.items():
        found = []
        for ref in refs:
            axioms = ols.class_axioms(ref)
            if axioms is None:
                continue
            starts = _first(axioms, STARTS_AT, "HsapDv:")
            ends = _first(axioms, ENDS_AT, "HsapDv:")
            name = (axioms.get("_label") or [None])[0]
            found.append(
                Window(
                    uberon_id=uberon_id,
                    ehdaa2_id=ref,
                    ehdaa2_name=name,
                    starts_at=starts,
                    starts_at_label=_label(starts),
                    ends_at=ends,
                    ends_at_label=_label(ends),
                    start_dpf=_dpf(starts, "start_dpf"),
                    # The *end* of the ending stage: the structure persists
                    # through the stage it ends at, not up to that stage's start.
                    end_dpf=_dpf(ends, "end_dpf"),
                )
            )
        out[uberon_id] = found
    return out


def uberon_for(ehdaa2_ids: list[str], ubergraph: Ubergraph) -> dict[str, list[str]]:
    """EHDAA2 id -> the UBERON terms that xref it, for a *given* set of ids.

    Bound, not scanned. The obvious version of this -- "every UBERON term with
    an EHDAA2 xref" -- is a filter scan over every ``hasDbXref`` triple in the
    store, and Ubergraph times out on it server-side at 120 s. Binding the
    objects with VALUES lets the store use its index instead, and the set we
    care about is only ever the precursors of the terms in play.

    The datatype on the literal is **required**, not decoration. Xrefs are
    stored as ``xsd:string``, and while RDF 1.1 says a plain literal and an
    ``xsd:string``-typed one are the same term, Ubergraph runs Blazegraph, which
    predates that and treats them as distinct. ``VALUES ?x { "EHDAA2:0000740" }``
    returns zero rows against data that is plainly there -- the same
    failure-looks-like-absence trap as querying the wrong named graph.
    """
    from .ubergraph import HAS_DBXREF, ONTOLOGY, curie

    if not ehdaa2_ids:
        return {}
    xsd_string = "^^<http://www.w3.org/2001/XMLSchema#string>"
    literals = " ".join(f'"{i}"{xsd_string}' for i in sorted(set(ehdaa2_ids)))
    rows = ubergraph.query(f"""
SELECT ?s ?x WHERE {{
  VALUES ?x {{ {literals} }}
  GRAPH <{ONTOLOGY}> {{ ?s <{HAS_DBXREF}> ?x }}
  FILTER(STRSTARTS(STR(?s), "http://purl.obolibrary.org/obo/UBERON_"))
}}""")
    out: dict[str, list[str]] = {i: [] for i in set(ehdaa2_ids)}
    for row in rows:
        out.setdefault(row["x"], []).append(curie(row["s"]))
    return out


def precursors(
    uberon_ids: list[str], ubergraph: Ubergraph, ols: Ols
) -> dict[str, list[dict[str, Any]]]:
    """EHDAA2's own ``develops_from``, mapped back onto UBERON.

    A second, human-specific precursor source independent of UBERON's own
    ``RO:0002202``. Agreement between the two is evidence; a precursor found by
    one and not the other is a case for a dossier rather than a silent pick. The
    two do disagree in practice: for liver, Ubergraph gives septum transversum
    and liver bud, EHDAA2 gives hepatic diverticulum and septum transversum
    mesenchyme.
    """
    if not uberon_ids:
        return {}
    xrefs = ubergraph.xrefs(uberon_ids, source="EHDAA2")

    per_term: dict[str, list[tuple[str, str | None]]] = {}
    wanted: set[str] = set()
    for uberon_id, refs in xrefs.items():
        found: list[tuple[str, str | None]] = []
        for ref in refs:
            axioms = ols.class_axioms(ref)
            if axioms is None:
                continue
            for precursor in axioms.get(DEVELOPS_FROM, []):
                if not precursor.startswith("EHDAA2:"):
                    continue
                detail = ols.class_axioms(precursor) or {}
                found.append((precursor, (detail.get("_label") or [None])[0]))
                wanted.add(precursor)
        per_term[uberon_id] = found

    back = uberon_for(sorted(wanted), ubergraph)
    uberon_labels = ubergraph.labels(
        sorted({u for p in wanted for u in back.get(p, [])})
    )
    out: dict[str, list[dict[str, Any]]] = {}
    for uberon_id, found in per_term.items():
        rows = []
        for precursor, name in found:
            for mapped in back.get(precursor, []) or [None]:
                rows.append(
                    {
                        "ehdaa2_id": precursor,
                        "ehdaa2_name": name,
                        "uberon_id": mapped,
                        "uberon_label": uberon_labels.get(mapped) if mapped else None,
                        "source": "ehdaa2",
                    }
                )
        out[uberon_id] = rows
    return out
