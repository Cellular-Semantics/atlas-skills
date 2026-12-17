"""Checking a document's citations against the store."""

from __future__ import annotations

import pytest

from paper_access import refs, store
from paper_access.errors import PaperAccessError
from paper_access.ids import Identifier
from paper_access.record import Attempt, Availability, LocalSource, Metadata

DOI = "10.1038/s41586-023-06812-z"
OTHER = "10.1016/j.cell.2021.04.048"


@pytest.fixture
def populated(tmp_path):
    record = Availability(
        input=DOI,
        ids={
            "doi": Identifier.given(DOI),
            "pmcid": Identifier.returned("PMC10769438", "europepmc"),
        },
        route="europepmc",
        local_source=LocalSource(
            kind="jats", path="source/paper.jats.xml", sha256="a" * 64, bytes=1
        ),
        metadata=Metadata(source_api="europepmc", retrieved_at="2026-01-01T00:00:00+00:00"),
        attempts=[Attempt("europepmc", "ok")],
        fetched_at="2026-01-01T00:00:00+00:00",
    )
    store.write(tmp_path, record)
    return tmp_path


def test_a_document_citing_only_what_is_in_the_store_passes(populated, tmp_path):
    doc = tmp_path / "report.md"
    doc.write_text(f"The atlas paper ({DOI}, PMC10769438) reports 5,322 clusters.")
    assert refs.check_document(doc, populated) == []


def test_an_identifier_the_store_does_not_hold_is_reported(populated, tmp_path):
    doc = tmp_path / "report.md"
    doc.write_text(f"Also see {OTHER}, which we definitely read.")
    problems = refs.check_document(doc, populated)
    assert problems == [{"kind": "doi", "value": OTHER, "problem": "not_in_store"}]


def test_the_check_is_one_directional(populated, tmp_path):
    """A report covering a subset of the corpus is the normal case, so papers
    the document does not cite are never complained about."""
    doc = tmp_path / "report.md"
    doc.write_text("No identifiers at all in this one.")
    assert refs.check_document(doc, populated) == []


CANDIDATE_PMID = "38168772"


@pytest.fixture
def with_candidate(tmp_path):
    """A paper whose DOI was given, and whose PMID a search proposed and nobody
    has confirmed."""
    record = Availability(
        input="Gopee 2024",
        ids={
            "doi": Identifier.given(DOI),
            "pmid": Identifier(CANDIDATE_PMID, "europepmc", "2026-01-01T00:00:00+00:00", False),
        },
        route="none",
        gap={"what": "x", "reason": "y"},
        attempts=[Attempt("europepmc", "unavailable")],
    )
    store.write(tmp_path, record)
    return tmp_path


def _check(root, text):
    doc = root / "report.md"
    doc.write_text(text)
    return refs.check_document(doc, root)


@pytest.mark.parametrize(
    "text",
    [
        f"Gopee 2024 is PMID: {CANDIDATE_PMID}.",
        f"The skin atlas (PMID {CANDIDATE_PMID}) maps prenatal development.",
        f"- Gopee et al. 2024, Nature. PMID: {CANDIDATE_PMID}\n- Another line may be fine.",
    ],
)
def test_a_candidate_stated_as_fact_is_flagged_as_unconfirmed(with_candidate, text):
    """#78: stating a candidate as the paper is a claim nobody has checked."""
    assert _check(with_candidate, text) == [
        {
            "kind": "pmid",
            "value": CANDIDATE_PMID,
            "problem": "unconfirmed",
            "candidate_for": "Gopee 2024",
        }
    ]


@pytest.mark.parametrize(
    "text",
    [
        f"Candidate PMID: {CANDIDATE_PMID} awaiting confirmation.",
        f"Gopee 2024 may be PMID: {CANDIDATE_PMID}; please confirm.",
        f"Is Gopee 2024 PMID: {CANDIDATE_PMID}?",
        f"The search suggested PMID {CANDIDATE_PMID}, which is not yet confirmed.",
        f"Gopee 2024 is possibly PMID: {CANDIDATE_PMID}.",
        f"The skin atlas could be the one at doi:{DOI} or PMID {CANDIDATE_PMID}?",
    ],
)
def test_a_candidate_asked_about_passes(with_candidate, text):
    """A document putting the question to a person is not making a claim."""
    assert _check(with_candidate, text) == []


def test_confirmed_is_a_claim_not_a_hedge(with_candidate):
    found = _check(with_candidate, f"The confirmed PMID: {CANDIDATE_PMID}.")
    assert found[0]["problem"] == "unconfirmed"


@pytest.mark.parametrize(
    "text",
    [
        f"Gopee et al. showed that keratinocytes may regulate it (PMID: {CANDIDATE_PMID}).",
        f"This is likely the largest skin atlas, PMID: {CANDIDATE_PMID}.",
    ],
)
def test_a_modal_word_about_the_science_does_not_excuse_a_claim(with_candidate, text):
    """Science is written in "may" and "likely"; only one right before the
    identifier asks which paper it is."""
    assert _check(with_candidate, text)[0]["problem"] == "unconfirmed"


def test_a_hedge_in_another_sentence_does_not_cover_a_claim(with_candidate):
    text = f"Some of these may be wrong. Gopee 2024 is PMID: {CANDIDATE_PMID}."
    assert _check(with_candidate, text)[0]["problem"] == "unconfirmed"


def test_the_confirmed_identifiers_of_the_same_record_still_pass(with_candidate):
    assert _check(with_candidate, f"Gopee 2024 is {DOI}.") == []


def test_a_value_confirmed_in_any_record_is_not_a_candidate(with_candidate):
    """The same PMID confirmed elsewhere in the store is vouched for."""
    record = Availability(
        input=CANDIDATE_PMID,
        ids={"pmid": Identifier.given(CANDIDATE_PMID)},
        route="none",
        gap={"what": "x", "reason": "y"},
        attempts=[Attempt("europepmc", "unavailable")],
    )
    store.write(with_candidate, record)
    assert _check(with_candidate, f"Gopee 2024 is PMID: {CANDIDATE_PMID}.") == []


def test_the_message_for_a_candidate_says_to_ask_and_how_to_write_it(with_candidate):
    doc = with_candidate / "report.md"
    doc.write_text(f"Gopee 2024 is PMID: {CANDIDATE_PMID}. See also {OTHER}.")
    problems = refs.check_document(doc, with_candidate)
    assert [p["problem"] for p in problems] == ["not_in_store", "unconfirmed"]
    message = refs.describe(problems, doc, with_candidate)
    assert OTHER in message and "from memory" in message
    assert CANDIDATE_PMID in message and "'Gopee 2024'" in message
    assert "Once they confirm it" in message and "please confirm" in message


def test_a_missing_document_says_so(tmp_path):
    with pytest.raises(PaperAccessError, match="no such file"):
        refs.check_document(tmp_path / "nope.md", tmp_path)


def test_the_message_tells_you_what_to_do_and_what_not_to(populated, tmp_path):
    doc = tmp_path / "report.md"
    doc.write_text(f"see {OTHER}")
    problems = refs.check_document(doc, populated)
    message = refs.describe(problems, doc, populated)
    assert OTHER in message
    assert "paper-access fetch" in message
    assert "from memory" in message


def test_an_empty_store_makes_every_citation_unknown(tmp_path):
    doc = tmp_path / "report.md"
    doc.write_text(f"see {DOI}")
    assert refs.check_document(doc, tmp_path / "empty") == [
        {"kind": "doi", "value": DOI, "problem": "not_in_store"}
    ]
