"""The citation check's catch rate, pinned. Offline and free.

See refs_catch_rate.py for what the mutations are and what the rates mean.
"""
import pytest

pytest.importorskip("paper_access")

from refs_catch_rate import CATCHABLE, CONTROLS, MUTATIONS, NOT_CATCHABLE, measure


@pytest.fixture(scope="module")
def result():
    return measure()


def test_the_clean_document_passes(result):
    """A check that flags a correct document gets switched off."""
    assert result["unmutated"]["problems"] == []


def test_every_class_is_in_exactly_one_group():
    assert CATCHABLE | CONTROLS | NOT_CATCHABLE == set(MUTATIONS)
    assert not (CATCHABLE & CONTROLS or CATCHABLE & NOT_CATCHABLE or CONTROLS & NOT_CATCHABLE)


@pytest.mark.parametrize("name", sorted(CATCHABLE))
def test_every_catchable_mutation_names_the_altered_identifier_every_time(result, name):
    m = result["mutations"][name]
    assert m["applied"] >= 1, "the mutation never applied"
    assert m["caught"] == m["applied"]


@pytest.mark.parametrize("name", sorted(CONTROLS))
def test_a_correct_citation_in_another_form_is_never_flagged(result, name):
    m = result["mutations"][name]
    assert m["applied"] >= 1, "the control never applied"
    assert m["caught"] == 0


@pytest.mark.parametrize("name", sorted(NOT_CATCHABLE))
def test_the_stated_limits_are_not_caught(result, name):
    """If one of these starts being caught, the limit in SKILL.md and the README
    is out of date (and the clean-document test should say whether it now flags
    something correct)."""
    m = result["mutations"][name]
    assert m["applied"] == 1
    assert m["caught"] == 0
