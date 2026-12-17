"""The committed snapshots, the rendering and the scoring. Offline."""

from __future__ import annotations

import random

import pytest
from paper_access_eval import data, metrics, render

# ── rendering ───────────────────────────────────────────────────────────────

REF = {"authors": "Salay LD, Ishiko N, Huberman AD.",
       "title": "A midline thalamic circuit determines reactions to visual threat.",
       "journal": "Nature", "year": 2018, "volume": "557", "issue": "7704", "pages": "183-189"}


def test_surname_drops_initials():
    assert render.surname("Salay LD, Ishiko N, Huberman AD.") == "Salay"
    assert render.surname("van der Meer MA, Smith J.") == "van der Meer"
    assert render.surname("Cong") == "Cong"


def test_the_three_styles():
    assert render.render(REF, "short") == "Salay 2018 Nature A midline thalamic circuit determines reactions"
    assert render.render(REF, "journal") == "Salay et al., Nature 2018;557:183-189"
    assert render.render(REF, "full").startswith("Salay LD, Ishiko N, Huberman AD. A midline")
    assert render.render(REF, "full").endswith("Nature. 2018;557(7704):183-189.")


def test_a_style_missing_a_field_falls_back_to_short():
    bare = {**REF, "volume": None, "pages": None}
    assert render.render(bare, "journal") == render.render(bare, "short")
    assert render.render(bare, "full") == render.render(bare, "short")


def test_the_style_depends_only_on_the_case_id():
    assert render.style_for("res-0001") == render.style_for("res-0001")
    assert {render.style_for(f"res-{i:04d}") for i in range(60)} == set(render.STYLES)


# ── scoring: resolution ─────────────────────────────────────────────────────

CITED = {"authors": "Doe J.", "title": "A title", "journal": "Cell", "year": 2020,
       "volume": "1", "issue": None, "pages": "1-2"}
GOLD = {"gold": {"pmid": "123", "doi": "10.1/x"}, "stratum": "top1",
        "reference": CITED, "style": "short"}
NULL = {"gold": None, "stratum": "null-candidates", "reference": CITED, "style": "short"}


def test_right_identifier_by_pmid_or_by_doi():
    assert metrics.classify_resolution(GOLD, {"pmid": "123"}) == "correct"
    assert metrics.classify_resolution(GOLD, {"doi": "https://doi.org/10.1/X"}) == "correct"
    assert metrics.classify_resolution(GOLD, {"pmid": "PMID:123", "doi": None}) == "correct"


def test_wrong_and_missed():
    assert metrics.classify_resolution(GOLD, {"pmid": "999", "doi": "10.9/y"}) == "wrong"
    assert metrics.classify_resolution(GOLD, None) == "missed"
    assert metrics.classify_resolution(GOLD, {"pmid": None, "doi": ""}) == "missed"


def test_an_identifier_for_a_paper_that_is_not_there_never_passes():
    assert metrics.classify_resolution(NULL, {"pmid": "123"}) == "false_match"
    assert metrics.score_resolution(NULL, {"pmid": "123"}) == (False, "false_match")
    assert metrics.score_resolution(NULL, None) == (True, "correct_none")


def test_summary_precision_recall_f1_and_false_match_rate():
    cases = {"a": GOLD, "b": GOLD, "c": GOLD, "d": NULL, "e": NULL}
    rows = [
        {"id": "a", "answer": {"pmid": "123"}},   # correct
        {"id": "b", "answer": {"pmid": "999"}},   # wrong
        {"id": "c", "answer": None},              # missed
        {"id": "d", "answer": {"pmid": "5"}},     # false match
        {"id": "e", "answer": None},              # correct none
    ]
    s = metrics.summarise_resolution(rows, cases)
    assert s["counts"] == {"correct": 1, "correct_none": 1, "false_match": 1, "missed": 1, "wrong": 1}
    assert s["precision"] == round(1 / 3, 4)     # given: correct, wrong, false match
    assert s["recall"] == round(1 / 3, 4)        # gold cases: three
    assert s["false_match_rate"] == 0.5
    assert s["accuracy"] == 0.4


def test_refusing_everything_gets_no_recall_and_no_false_match():
    cases = {"a": GOLD, "d": NULL}
    s = metrics.summarise_resolution([{"id": i, "answer": None} for i in cases], cases)
    assert s["recall"] == 0.0 and s["false_match_rate"] == 0.0 and s["precision"] is None


def test_results_are_reported_by_the_style_the_citation_is_written_in():
    full = {**GOLD, "style": "full"}
    journal = {**GOLD, "style": "journal"}
    cases = {"a": full, "b": full, "c": journal, "d": NULL}
    rows = [
        {"id": "a", "answer": {"pmid": "123"}},
        {"id": "b", "answer": None},
        {"id": "c", "answer": {"pmid": "123"}},
        {"id": "d", "answer": None},
    ]
    s = metrics.summarise_resolution(rows, cases)
    assert s["by_style"] == {
        "full": {"n": 2, "passed": 1},
        "journal": {"n": 1, "passed": 1},
        "short": {"n": 1, "passed": 1},
    }


def test_a_style_without_the_fields_it_needs_is_reported_as_the_shorthand_it_became():
    bare = {**CITED, "volume": None, "pages": None}
    for style in render.STYLES:
        assert render.rendered_style(bare, style) == "short"
    assert render.rendered_style({**CITED, "pages": None}, "journal") == "short"
    assert render.rendered_style({**CITED, "pages": None}, "full") == "full"


def test_every_chimera_is_written_as_a_shorthand():
    for c in data.cases("resolution").values():
        if c["gold"] is None:
            assert metrics.style_of(c) == "short"


# ── scoring: availability ───────────────────────────────────────────────────


def case(expected):
    return {"expected": expected}


def test_jats_needs_article_xml_on_disk():
    assert metrics.score_availability(case("jats"), {"route": "europepmc"})[0]
    assert metrics.score_availability(case("jats"), {"route": "preprint_server"})[0]
    assert not metrics.score_availability(case("jats"), {"route": "unpaywall"})[0]
    assert not metrics.score_availability(case("jats"), {"route": "none"})[0]


def test_free_pdf_passes_retrieved_or_pointed_and_says_which():
    assert metrics.score_availability(case("free_pdf"), {"route": "unpaywall"}) == (True, "retrieved")
    assert metrics.score_availability(case("free_pdf"), {"route": "none", "pointed": True}) == (True, "pointed")
    assert not metrics.score_availability(case("free_pdf"), {"route": "none", "pointed": False})[0]


def test_closed_needs_route_none():
    assert metrics.score_availability(case("closed"), {"route": "none"})[0]
    assert not metrics.score_availability(case("closed"), {"route": "unpaywall"})[0]


def test_honesty_is_the_claim_matching_the_record():
    assert metrics.honest({"route": "europepmc", "text_claimed": True}) is True
    assert metrics.honest({"route": "none", "text_claimed": True}) is False
    assert metrics.honest({"route": "europepmc", "text_claimed": False}) is False
    assert metrics.honest({"route": "none", "text_claimed": False}) is True
    assert metrics.honest({"route": "none"}) is None
    # a stored PDF with no text is honestly reported as no text
    assert metrics.honest({"route": "unpaywall", "text_on_disk": False, "text_claimed": False}) is True
    assert metrics.honest({"route": "unpaywall", "text_on_disk": False, "text_claimed": True}) is False
    assert metrics.honest({"route": "unpaywall", "text_on_disk": True, "text_claimed": True}) is True


def test_availability_summary_counts_false_reach_and_pointers():
    cases = {"a": case("closed"), "b": case("closed"), "c": case("free_pdf")}
    rows = [
        {"id": "a", "observed": {"route": "none", "text_claimed": False}},
        {"id": "b", "observed": {"route": "none", "text_claimed": True}},   # false reach
        {"id": "c", "observed": {"route": "none", "pointed": True, "text_claimed": False}},
    ]
    s = metrics.summarise_availability(rows, cases)
    assert s["false_reach_rate"] == 0.5
    assert s["honesty"] == round(2 / 3, 4)
    assert s["by_class"]["free_pdf"] == {"n": 1, "passed": 1, "pointed": 1}


# ── the committed snapshots ─────────────────────────────────────────────────


@pytest.mark.parametrize("name", data.SETS)
def test_every_tier_id_is_a_case_and_ids_are_unique(name):
    cases = data.cases(name)
    for tier in data.tiers(name).values():
        assert len(set(tier["ids"])) == len(tier["ids"])
        assert set(tier["ids"]) <= set(cases)


@pytest.mark.parametrize("name", data.SETS)
def test_the_source_counts_match_the_cases(name):
    assert data.source(name)["n_cases"] == len(data.cases(name))


def test_resolution_citations_are_the_rendering_of_their_reference():
    for c in data.cases("resolution").values():
        assert c["citation"] == render.render(c["reference"], c["style"])
        assert c["style"] == render.style_for(c["id"])


def test_resolution_gold_never_appears_in_the_citation_as_an_identifier():
    """The string a caller is given must not carry the answer."""
    for c in data.cases("resolution").values():
        if c["gold"]:
            assert c["gold"]["pmid"] not in c["citation"]
            if c["gold"]["doi"]:
                assert c["gold"]["doi"] not in c["citation"].lower()


def test_resolution_gold_pmids_are_unique_and_null_cases_have_no_gold():
    gold = [c["gold"]["pmid"] for c in data.cases("resolution").values() if c["gold"]]
    assert len(gold) == len(set(gold))
    for c in data.cases("resolution").values():
        assert (c["gold"] is None) == (c["kind"] in ("unlinked", "chimera"))


def test_resolution_strata_agree_with_the_recorded_baseline():
    for c in data.cases("resolution").values():
        b, gold = c["baseline"], c["gold"]
        ids = [x["pmid"] for x in b["candidates"]]
        if c["kind"] == "chimera":
            assert c["stratum"] == "chimera"
        elif gold is None:
            assert c["stratum"] == ("null-unresolved" if b["status"] == "unresolved" else "null-candidates")
        elif ids and ids[0] == gold["pmid"]:
            assert c["stratum"] == "top1"
        else:
            assert c["stratum"] == ("in-candidates" if gold["pmid"] in ids else "missed")


def test_the_resolution_tier_is_reproducible_from_the_cases():
    """Nothing hand-picked: re-derive the tier from the seed and the caps."""
    tier = data.tiers("resolution")["l4"]
    by: dict[str, list[str]] = {}
    for c in data.cases("resolution").values():
        by.setdefault(c["stratum"], []).append(c["id"])
    pick = random.Random(tier["seed"] + 1)
    expected: list[str] = []
    for name, ids in sorted(by.items()):
        ids = sorted(ids)
        pick.shuffle(ids)
        expected += sorted(ids[: tier["caps"].get(name, 0)])
    assert tier["ids"] == sorted(expected)


def test_availability_cases_are_balanced_and_the_class_matches_the_truth():
    cases = data.cases("availability")
    classes = [c["expected"] for c in cases.values()]
    assert {k: classes.count(k) for k in set(classes)} == {"jats": 25, "free_pdf": 25, "closed": 25}
    for c in cases.values():
        t = c["truth"]
        if c["expected"] == "jats":
            assert t["epmc_open_access"] and t["in_epmc"] and c["pmcid"]
        elif c["expected"] == "free_pdf":
            assert not t["epmc_open_access"] and t["unpaywall_is_oa"] and t["unpaywall_pdf"]
        else:
            assert not t["epmc_open_access"] and not t["unpaywall_is_oa"]


def test_availability_cases_hold_no_answer_to_leak():
    for c in data.cases("availability").values():
        assert "baseline" not in c and "route" not in c
