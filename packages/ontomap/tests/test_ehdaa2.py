"""The staging chain, against a fake OLS4 and the real vendored HsapDv table.

The EHDAA2 axioms here are the real ones, copied from OLS4 responses, so the
predicate mapping (starts_at -> RO:0002496, ends_at -> RO:0002497) is pinned by
a test rather than by a comment. A live check in test_live.py asserts OLS4 still
serves them that way.
"""

from conftest import FakeOls, FakeUbergraph
from ontomap import ehdaa2

GRAPH = FakeUbergraph(
    xrefs={
        "UBERON:0002107": ["EHDAA2:0000997"],       # liver
        "UBERON:0004161": ["EHDAA2:0001829"],       # septum transversum
        "UBERON:0002097": ["EHDAA2:0001844"],       # skin
        "UBERON:0000001": ["EHDAA2:9999999"],       # xref to something OLS lacks
    }
)



def test_the_chain_reaches_days_from_a_uberon_term():
    window = ehdaa2.windows(["UBERON:0002107"], GRAPH, FakeOls())["UBERON:0002107"][0]
    assert window.ehdaa2_id == "EHDAA2:0000997"
    assert window.ehdaa2_name == "liver"
    assert window.starts_at == "HsapDv:0000019"
    assert window.starts_at_label == "Carnegie stage 12"
    assert window.start_dpf == 26.0


def test_a_lower_bound_refutes_a_too_early_sample():
    window = ehdaa2.windows(["UBERON:0002107"], GRAPH, FakeOls())["UBERON:0002107"][0]
    assert window.covers(20) is False      # liver does not exist yet
    assert window.covers(30) is True


def test_a_closed_window_refutes_a_too_late_sample():
    window = ehdaa2.windows(["UBERON:0004161"], GRAPH, FakeOls())["UBERON:0004161"][0]
    assert window.covers(20) is True
    assert window.covers(500) is False


def test_an_open_window_says_it_cannot_say():
    """Absence of a bound is absence of evidence, not evidence of absence.

    EHDAA2 closes only 1,058 of its 2,444 staged terms. Reading an open end as a
    refutation would replace correct mature terms with precursors wholesale.
    """
    from ontomap.ehdaa2 import Window

    open_window = Window("UBERON:x", "EHDAA2:x", "x", None, None, None, None, None, None)
    assert open_window.covers(30) is None


def test_the_predicate_mapping_is_pinned():
    assert (ehdaa2.STARTS_AT, ehdaa2.ENDS_AT) == ("RO:0002496", "RO:0002497")
    assert ehdaa2.DEVELOPS_FROM == "RO:0002202"


def test_an_xref_ols_cannot_resolve_is_dropped_not_fabricated():
    assert ehdaa2.windows(["UBERON:0000001"], GRAPH, FakeOls())["UBERON:0000001"] == []


def test_only_the_terms_in_play_are_fetched():
    """One request per term is affordable only because the set stays small."""
    ols = FakeOls()
    ehdaa2.windows(["UBERON:0002107", "UBERON:0004161"], GRAPH, ols)
    assert ols.calls == ["EHDAA2:0000997", "EHDAA2:0001829"]
