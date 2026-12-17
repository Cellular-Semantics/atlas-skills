"""Pins the catch rate of `oq check` on mutated mapping reports (issue #11, L3)."""
from __future__ import annotations

import copy
import sys
from pathlib import Path

import pytest

pytest.importorskip("onto_query.check")
sys.path.insert(0, str(Path(__file__).parent))

import mapping_catch_rate as mcr  # noqa: E402
from onto_query import check  # noqa: E402


@pytest.fixture(scope="module")
def res():
    return mcr.measure()


def test_every_catchable_class_is_caught_every_time(res):
    for name, r in res["catchable"].items():
        assert r["n"] > 0, f"{name} applies to no record"
        assert r["rate"] == 1, f"{name}: {r}"


def test_no_control_is_ever_flagged(res):
    for name, r in res["control"].items():
        assert r["n"] > 0 and r["flagged"] == 0, f"{name}: {r}"


def test_the_judgement_classes_are_measured_and_not_caught(res):
    """The stated limit: a real, consistent term that is the wrong sense."""
    for name, r in res["not catchable"].items():
        assert r["n"] > 0 and r["flagged"] == 0, f"{name}: {r}"


#: The problem each class must be caught *by*, so no catch is another check's.
REASON = {
    "made_up_curie": "is not a term of",
    "digit_off_curie_label_kept": "name different terms",
    "label_of_another_term": "name different terms",
    "synonym_as_label": "one of its synonyms",
    "input_wording_as_label": ".label ",
    "imported_term": "is not defined by",
    "term_of_another_ontology": "is not a term of",
    "obsolete_term": "is obsolete in",
    "unknown_ontology": "is not an ontology OLS4 holds",
    "rival_made_up": "rejected[0].curie",
    "rival_label_wrong": "rejected[0].label",
    "rival_is_the_answer": "is the answer itself",
}


@pytest.mark.parametrize("name", sorted(REASON))
def test_each_class_is_caught_for_its_own_reason(name):
    mutate = mcr.CATCHABLE[name]
    for i, rec in enumerate(mcr.CLEAN):
        mutated = mutate(rec)
        if mutated is None:
            continue
        report = copy.deepcopy(mcr.CLEAN)
        report[i] = mutated
        problems, _ = check.check(report, mcr.World())
        assert len(problems) == 1, (name, rec["id"], problems)
        assert REASON[name] in problems[0], (name, rec["id"], problems)


def test_every_lookup_class_has_a_reason():
    shape = {"resolved_without_curie", "unresolved_with_curie", "curie_as_iri",
             "confidence_field", "unknown_move", "no_release"}
    assert set(mcr.CATCHABLE) == set(REASON) | shape


def test_the_script_exits_0_when_the_bar_is_met(capsys):
    assert mcr.main([]) == 0
    assert "digit_off_curie_label_kept" in capsys.readouterr().out
