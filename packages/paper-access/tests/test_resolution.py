"""`resolve` output is declared in resolution.schema.json: three statuses, and
a rule broken once per case. Also one valid record per route, so the guarantees
SKILL.md states for each route are ones `record.check` really enforces."""

from __future__ import annotations

import copy

import pytest

from paper_access import cli
from paper_access.errors import PaperAccessError
from paper_access.ids import Identifier
from paper_access.record import (
    AstaIndexing,
    Attempt,
    Availability,
    LocalSource,
    check,
    resolution_schema,
    validate_resolution,
)

NOW = "2026-01-01T00:00:00+00:00"

CONFIRMED = {"input": "10.1038/x", "status": "confirmed", "kind": "doi", "value": "10.1038/x"}
CANDIDATES = {
    "input": "Gopee 2024 prenatal skin atlas",
    "status": "candidates",
    "candidates": [
        {
            "source_api": "europepmc",
            "doi": "10.1038/y",
            "pmid": "123",
            "title": "A prenatal skin atlas",
            "authors": ["Gopee"],
            "year": 2024,
            "journal": "Nature",
        }
    ],
}
UNRESOLVED = {"input": "no such paper", "status": "unresolved", "reason": "no Europe PMC match"}


@pytest.mark.parametrize("entry", [CONFIRMED, CANDIDATES, UNRESOLVED])
def test_each_status_validates(entry):
    validate_resolution({"resolved": [entry]})


def _broken(entry, **changes):
    out = copy.deepcopy(entry)
    for key, value in changes.items():
        if value is None:
            out.pop(key, None)
        else:
            out[key] = value
    return out


BAD = {
    "unknown status": _broken(CONFIRMED, status="guessed"),
    "confirmed without a value": _broken(CONFIRMED, value=None),
    "confirmed with a bad kind": _broken(CONFIRMED, kind="isbn"),
    "confirmed carrying candidates": _broken(CONFIRMED, candidates=CANDIDATES["candidates"]),
    "candidates that are empty": _broken(CANDIDATES, candidates=[]),
    "candidates without a status-specific list": _broken(CANDIDATES, candidates=None),
    "candidate with no identifier": _broken(
        CANDIDATES, candidates=[{"source_api": "europepmc", "title": "x"}]
    ),
    "candidate carrying a confirmed flag": _broken(
        CANDIDATES,
        candidates=[{"source_api": "europepmc", "doi": "10.1/x", "confirmed": True}],
    ),
    "candidates that also claim a value": _broken(CANDIDATES, value="10.1038/y"),
    "unresolved without a reason": _broken(UNRESOLVED, reason=None),
    "unresolved with an empty reason": _broken(UNRESOLVED, reason=""),
    "unresolved that invents an identifier": _broken(UNRESOLVED, value="10.1038/y"),
    "missing input": _broken(CONFIRMED, input=None),
}


@pytest.mark.parametrize("entry", list(BAD.values()), ids=list(BAD))
def test_each_rule_broken_is_rejected(entry):
    with pytest.raises(PaperAccessError, match="resolution invalid"):
        validate_resolution({"resolved": [entry]})


def test_the_envelope_is_required():
    with pytest.raises(PaperAccessError):
        validate_resolution({"results": [CONFIRMED]})


def test_schema_is_self_describing():
    schema = resolution_schema()
    assert schema["title"] == "PaperResolution"
    assert "never confirmed" in schema["description"] or "never" in schema["description"]


def test_the_cli_prints_the_resolution_schema(capsys):
    assert cli.main(["schema", "--resolution"]) == 0
    out = capsys.readouterr().out
    assert '"PaperResolution"' in out


def test_the_cli_validates_its_own_resolve_output(capsys, monkeypatch):
    from paper_access import waterfall

    monkeypatch.setattr(
        waterfall, "resolve", lambda raw, **kw: {"input": raw, "status": "guessed"}
    )
    with pytest.raises(PaperAccessError, match="resolution invalid"):
        cli.cmd_resolve(cli.build_parser().parse_args(["resolve", "--id", "x"]))


# -- one valid record per route -------------------------------------------


def _record(route, **kw):
    base = dict(
        input="10.1038/x",
        ids={"doi": Identifier.given("10.1038/x")},
        route=route,
        attempted_at=NOW,
    )
    base.update(kw)
    return Availability(**base)


def _bytes(kind, path):
    return LocalSource(kind=kind, path=path, sha256="a" * 64, bytes=10)


ROUTE_RECORDS = {
    "europepmc": _record(
        "europepmc",
        local_source=_bytes("jats", "source/paper.jats.xml"),
        attempts=[Attempt("europepmc", "ok", "article XML")],
        fetched_at=NOW,
    ),
    "preprint_server": _record(
        "preprint_server",
        local_source=_bytes("jats", "source/paper.jats.xml"),
        attempts=[
            Attempt("europepmc", "unavailable", "no record"),
            Attempt("preprint_server", "ok", "bioRxiv XML"),
        ],
        fetched_at=NOW,
    ),
    "unpaywall": _record(
        "unpaywall",
        local_source=_bytes("pdf", "source/paper.pdf"),
        attempts=[
            Attempt("europepmc", "unavailable", "no record"),
            Attempt("unpaywall", "ok", "PDF"),
        ],
        oa_candidates=[{"url": "http://x", "url_for_pdf": "http://x.pdf", "used": True}],
        fetched_at=NOW,
    ),
    "manual": _record(
        "manual",
        local_source=_bytes("pdf", "source/paper.pdf"),
        attempts=[Attempt("manual", "ok", "supplied by the user")],
        fetched_at=NOW,
    ),
    "asta": _record(
        "asta",
        asta=AstaIndexing(
            band="full", probed_at=NOW, n_snippets=40, n_sections=12, n_ref_mentions=200
        ),
        attempts=[
            Attempt("europepmc", "unavailable", "no record"),
            Attempt("asta_probe", "ok", "40 snippets"),
        ],
    ),
    "none": _record(
        "none",
        attempts=[Attempt("europepmc", "unavailable", "no record")],
        gap={"what": "10.1038/x", "reason": "no route produced the text", "action": "adopt a copy"},
    ),
}


@pytest.mark.parametrize("route", list(ROUTE_RECORDS))
def test_a_record_for_each_route_passes_the_check(route):
    assert check(ROUTE_RECORDS[route].to_dict()) == []


def test_every_route_in_the_schema_has_an_example():
    from paper_access.record import schema

    assert set(schema()["properties"]["route"]["enum"]) == set(ROUTE_RECORDS)
