"""The three channels, and the refusals that matter more than the matches."""

from conftest import FakeOls, FakeUbergraph, retriever

# A miniature UBERON containing exactly the shapes that caused trouble.
STRINGS = [
    ("UBERON:0002107", "liver", "label"),
    ("UBERON:0002097", "skin of body", "label"),
    ("UBERON:0002097", "skin", "related"),
    ("UBERON:0000014", "zone of skin", "label"),
    ("UBERON:0000014", "skin", "exact"),
    ("UBERON:0001003", "skin epidermis", "label"),
    ("UBERON:0001003", "skin", "broad"),
    ("UBERON:0018303", "adrenal tissue", "label"),
    ("UBERON:0002369", "adrenal gland", "label"),
    ("UBERON:0002369", "adrenal", "related"),
    ("UBERON:0000955", "brain", "label"),
    ("UBERON:0000955", "encephalon", "exact"),
    ("UBERON:0002048", "lung", "label"),
    ("UBERON:0001004", "respiratory system", "label"),
    ("UBERON:0001004", "lung", "broad"),
]
GRAPH = FakeUbergraph(strings=STRINGS)
R = retriever(GRAPH)


def test_exact_label_assigns():
    match = R.resolve("liver")
    assert (match.rule, match.term_id) == ("exact_label", "UBERON:0002107")


def test_a_unique_exact_synonym_assigns():
    match = R.resolve("encephalon")
    assert (match.rule, match.term_id) == ("exact_synonym", "UBERON:0000955")


def test_skin_does_not_become_zone_of_skin():
    """The unique-exact-synonym rule is not safe on its own.

    "skin" is a *unique exact synonym* of `zone of skin`, a grouping class,
    while `skin of body` -- the term intended -- carries it only as a related
    synonym. Uniqueness alone assigns the wrong term with no hesitation, so
    grouping classes cannot be assignable, and the string falls through to
    judgement with every candidate attached.
    """
    match = R.resolve("skin")
    assert match.term_id is None
    assert match.rule == "candidates_only"
    found = {c["id"]: c for c in match.candidates}
    assert "UBERON:0002097" in found
    # The scope is what a judge needs: it says why this one may not be assigned.
    assert found["UBERON:0002097"]["channels"]["exact_lookup"]["via"] == "related"


def test_a_sample_qualifier_is_dropped_from_the_query_not_from_the_label():
    """`adrenal tissue` is a real term and must not collapse onto `adrenal`.

    Found against CELLxGENE's fetal atlas: `Adrenal` was assigned
    `adrenal tissue` on 7 samples and `Muscle` got `muscle tissue` on 8,
    because "tissue" was stripped from the ontology label as well as from the
    query. Normalisation is query expansion only.
    """
    assert R.resolve("Adrenal").term_id is None          # only a related synonym
    assert R.resolve("adrenal tissue").term_id == "UBERON:0018303"


def test_normalisation_still_reaches_a_qualified_author_string():
    graph = FakeUbergraph(strings=STRINGS)
    assert retriever(graph).resolve("fetal liver tissue").term_id == "UBERON:0002107"


def test_nothing_matched_means_no_id():
    for text in ("upper reproductive tract", "mid vertebrae", "internal organs"):
        match = R.resolve(text)
        assert match.term_id is None, f"{text!r} must not resolve"
        assert match.needs_review


def test_a_broad_synonym_never_assigns_over_a_label():
    assert R.resolve("lung").term_id == "UBERON:0002048"


def test_two_exact_labels_is_an_ambiguity_not_a_tie():
    graph = FakeUbergraph(strings=[("UBERON:1", "node", "label"), ("UBERON:2", "node", "label")])
    match = retriever(graph).resolve("node")
    assert match.term_id is None
    assert match.rule == "ambiguous_exact_match"


def test_search_contributes_candidates_but_never_an_assignment():
    """Ranked retrieval is recall. Taking its top hit is the single most
    damaging failure this package exists to prevent."""
    ols = FakeOls(results={"mid vertebrae": [
        {"id": "UBERON:0001402", "label": "longissimus cervicis muscle",
         "definition": None, "source": "ols_search", "rank": 1},
    ]})
    match = retriever(FakeUbergraph(strings=STRINGS), ols).resolve("mid vertebrae")
    assert match.term_id is None
    found = {c["id"]: c for c in match.candidates}
    assert found["UBERON:0001402"]["channels"]["search"]["rank"] == 1
    assert found["UBERON:0001402"]["assignable"] is False


def test_channel_support_is_recorded_because_agreement_is_the_signal():
    """Neither a coverage threshold nor a lexical check separates `skin`, where
    generalising is right, from `mid vertebrae`, where it is not. What does is
    that `skin` is found by exact lookup *as well*, and `mid vertebrae` only by
    generalisation."""
    hits = [{"id": f"UBERON:900{i}", "label": f"part {i}", "definition": None,
             "source": "ols_search", "rank": i} for i in range(1, 5)]
    graph = FakeUbergraph(
        strings=STRINGS,
        shared={"skin": [{"id": "UBERON:0002097", "label": "skin of body",
                          "definition": None, "covers": 4, "of": 4, "coverage": 1.0,
                          "information_content": 45.4}]},
    )
    match = retriever(graph, FakeOls(results={"skin": hits})).resolve("skin")
    found = {c["id"]: c for c in match.candidates}
    assert found["UBERON:0002097"]["support"] == 2
    assert set(found["UBERON:0002097"]["channels"]) == {"exact_lookup", "generalisation"}


def test_a_thinly_covered_ancestor_is_not_a_generalisation():
    """Ranking shared ancestors by information content with no coverage floor
    surfaced `inguinal part of abdomen` for `skin` -- an ancestor of 1 hit of
    20, with the highest specificity in the set."""
    hits = [{"id": f"UBERON:900{i}", "label": f"part {i}", "definition": None,
             "source": "ols_search", "rank": i} for i in range(1, 5)]
    graph = FakeUbergraph(
        strings=[],
        shared={"q": [{"id": "UBERON:0008337", "label": "inguinal part of abdomen",
                       "definition": None, "covers": 1, "of": 4, "coverage": 0.25,
                       "information_content": 77.4}]},
    )
    match = retriever(graph, FakeOls(results={"q": hits})).resolve("q")
    assert "UBERON:0008337" not in {c["id"] for c in match.candidates}
