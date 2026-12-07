"""The retrieval record check's catch rate, pinned. Offline and free.

See retrieval_catch_rate.py for what the mutations are and what the rate means.
"""
import pytest

pytest.importorskip("dataset_retrieval")

from retrieval_catch_rate import (
    CATCHABLE,
    CONTROLS,
    NEEDS_OUTPUT,
    NEEDS_PROVENANCE,
    NOT_CATCHABLE,
    measure,
)


@pytest.fixture(scope="module")
def result():
    return measure()


def test_the_clean_records_pass(result):
    """A check that flags good records gets switched off."""
    assert all(v == {"problems": []} for v in result["unmutated_files"].values())


@pytest.mark.parametrize("name", sorted(CATCHABLE))
def test_every_catchable_class_is_always_caught(result, name):
    c = result["classes"][name]
    assert c["tried"] > 0, "the class applies to no record: the measurement measures nothing"
    assert c["caught"] == c["tried"], c


@pytest.mark.parametrize("name", sorted(CATCHABLE))
def test_without_provenance_exactly_the_listing_classes_are_lost(result, name):
    c = result["classes"][name]
    want = 0 if name in NEEDS_PROVENANCE else c["tried"]
    assert c["caught_without_provenance"] == want, c


@pytest.mark.parametrize("name", sorted(CATCHABLE))
def test_without_output_exactly_the_h5ad_classes_are_lost(result, name):
    c = result["classes"][name]
    want = 0 if name in NEEDS_OUTPUT else c["tried"]
    assert c["caught_without_output"] == want, c


@pytest.mark.parametrize("name", sorted(CONTROLS))
def test_controls_are_never_flagged(result, name):
    c = result["classes"][name]
    assert c["tried"] > 0 and c["caught"] == 0, c
    assert c["caught_without_provenance"] == 0 and c["caught_without_output"] == 0, c


@pytest.mark.parametrize("name", sorted(NOT_CATCHABLE))
def test_the_stated_limit_holds(result, name):
    """The check cannot tell a right file from a wrong one that is listed and whose qc
    agrees, nor a false reason. If this starts passing, the docs' stated limit is wrong."""
    c = result["classes"][name]
    assert c["tried"] > 0 and c["caught"] == 0, c
