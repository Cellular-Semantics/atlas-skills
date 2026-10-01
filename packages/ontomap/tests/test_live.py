"""Live checks against Ubergraph and OLS. Deselected by default; run with -m live.

These exist because the structural assumptions this package rests on are claims
about someone else's data, and a snapshot rebuild can quietly falsify one. They
are separate from the offline suite so that a service outage cannot turn CI red
for a reason that has nothing to do with the code.
"""

import pytest

from ontomap.ols import Ols
from ontomap.retrieval import Retriever
from ontomap.ubergraph import CONTAINMENT, CONTAINMENT_AND_CLASSIFICATION, Ubergraph

pytestmark = pytest.mark.live


@pytest.fixture(scope="module")
def graph():
    return Ubergraph()


@pytest.fixture(scope="module")
def finder(graph, ols):
    return Retriever(graph, ols, prefix="UBERON", ontology="uberon")


def test_the_axioms_live_in_the_graph_we_think_they_do(graph):
    """Querying the wrong graph returns zero rows, which reads as 'not asserted'.

    Both of these are empty in the `ontology` graph and populated in
    `nonredundant`. The mistake has been made twice; this is the tripwire.
    """
    rows = graph.query("""
SELECT (COUNT(*) AS ?n) WHERE {
  GRAPH <http://reasoner.renci.org/nonredundant> {
    ?s <http://purl.obolibrary.org/obo/RO_0002496> ?o
  }
  FILTER(STRSTARTS(STR(?s), "http://purl.obolibrary.org/obo/UBERON_"))
}""")
    assert int(rows[0]["n"]) > 1000


def test_skin_does_not_resolve_to_a_grouping_class(finder):
    assert finder.resolve("skin").term_id is None


def test_the_catalogue_of_disasters_still_refuses(finder):
    for text in ("upper reproductive tract", "mid vertebrae", "internal organs"):
        assert finder.resolve(text).term_id is None, text


def test_liver_is_not_asserted_under_viscus(graph):
    holds = graph.is_ancestor_of([("UBERON:0002323", "UBERON:0002107")])
    assert holds[("UBERON:0002323", "UBERON:0002107")] is False


def test_part_of_only_drops_the_grouping_class_that_ties_on_specificity(graph):
    parts = ["UBERON:0000995", "UBERON:0000002", "UBERON:0000996"]
    combined = graph.shared_ancestors({"q": parts}, via=CONTAINMENT_AND_CLASSIFICATION)["q"]
    containment = graph.shared_ancestors({"q": parts}, via=CONTAINMENT)["q"]
    full = len(parts)
    labels_combined = {a["label"] for a in combined if a["covers"] == full}
    labels_containment = {a["label"] for a in containment if a["covers"] == full}
    assert "subdivision of oviduct" in labels_combined
    assert "subdivision of oviduct" not in labels_containment
    assert "oviduct" in labels_containment


@pytest.fixture(scope="module")
def ols():

    return Ols()


def test_ols4_still_serves_the_ehdaa2_stage_relations(ols):
    """EHDAA2's obo-format relation names map onto RO in the OWL.

    This is the whole human staging route and it rests on a predicate mapping
    nothing in the data states: starts_at -> RO:0002496, ends_at -> RO:0002497.
    If OLS4 changes how it surfaces restrictions, the windows go silently empty
    and every precursor check turns into "cannot say".
    """
    from ontomap import ehdaa2

    axioms = ols.class_axioms("EHDAA2:0001829")   # septum transversum, both bounds
    assert axioms is not None
    assert axioms[ehdaa2.STARTS_AT] == ["HsapDv:0000014"]
    assert axioms[ehdaa2.ENDS_AT] == ["HsapDv:0000024"]
    assert axioms["_label"] == ["septum transversum"]


def test_the_full_staging_chain_resolves_live(graph, ols):
    from ontomap import ehdaa2

    found = ehdaa2.windows(["UBERON:0002107"], graph, ols)["UBERON:0002107"]
    assert found, "liver should carry an EHDAA2 xref"
    window = found[0]
    assert window.start_dpf == 26.0
    assert window.covers(20) is False and window.covers(30) is True


def test_an_xsd_string_literal_needs_its_datatype_in_values(graph):
    """Blazegraph does not unify plain and xsd:string literals; RDF 1.1 does.

    Xrefs are stored as ``xsd:string``. A VALUES clause binding the plain form
    returns zero rows against data that is plainly there -- the same
    absence-looks-like-a-fact trap as querying the wrong named graph, and it
    silently emptied every precursor-to-UBERON mapping until it was caught.
    """
    bare = graph.query("""
SELECT ?s WHERE {
  VALUES ?x { "EHDAA2:0000740" }
  GRAPH <http://reasoner.renci.org/ontology> {
    ?s <http://www.geneontology.org/formats/oboInOwl#hasDbXref> ?x }
}""")
    typed = graph.query("""
SELECT ?s WHERE {
  VALUES ?x { "EHDAA2:0000740"^^<http://www.w3.org/2001/XMLSchema#string> }
  GRAPH <http://reasoner.renci.org/ontology> {
    ?s <http://www.geneontology.org/formats/oboInOwl#hasDbXref> ?x }
}""")
    assert bare == [], "if this starts matching, Blazegraph changed and the note is stale"
    assert typed, "the typed form must match"


def test_the_precursor_to_uberon_mapping_resolves_and_is_not_a_scan(graph):
    import time

    from ontomap import ehdaa2

    started = time.monotonic()
    back = ehdaa2.uberon_for(["EHDAA2:0000740"], graph)
    elapsed = time.monotonic() - started
    assert back["EHDAA2:0000740"] == ["UBERON:0008835"]
    # The unbound version of this query times out server-side at 120 s.
    assert elapsed < 30
