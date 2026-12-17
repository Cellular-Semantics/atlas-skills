"""The skill's report schema (`report.schema.json`): well formed, in step with
the move vocabulary and the skill text, and strict where it says it is."""
from __future__ import annotations

import copy
import json
import re
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from moves import MOVES
from test_plugin_cases import REPORT

SKILL = Path(__file__).resolve().parents[2] / "plugins" / "onto-mapping" / "skills" / "map-to-ontology"
SCHEMA = json.loads((SKILL / "report.schema.json").read_text())
V = Draft202012Validator(SCHEMA)

RESOLVED = json.loads(REPORT)[0]
UNRESOLVED = {
    "schema_version": "1", "id": "r1", "ontology": "uberon",
    "ontology_release": {"ols4": "2025-05-28", "ubergraph": "2025-05-28",
                         "agree": True, "checked": "2026-12-16"},
    "curie": None, "label": None, "unresolved": True,
    "input_read_as": "cortex, with no organ anywhere in the record",
    "moves_used": ["exact"], "answered_by": None,
    "why_this_not_that": "cortex names a layer of several organs; nothing says which",
    "rejected": [{"curie": "UBERON:0001851", "reason": "assumes brain"}],
}
OUTSIDE_UBERGRAPH = {
    **UNRESOLVED, "ontology": "ehdaa2",
    "ontology_release": {"ols4": "2013-01-08", "ubergraph": None, "agree": None,
                         "checked": "2026-12-16"},
    "unavailable": ["common-ancestors: ehdaa2 is not in Ubergraph"],
}


def errors(report) -> list[str]:
    return [e.message for e in V.iter_errors([report])]


def test_the_schema_is_valid_2020_12():
    Draft202012Validator.check_schema(SCHEMA)
    assert SCHEMA["$schema"] == "https://json-schema.org/draft/2020-12/schema"


def test_the_move_enum_is_the_move_vocabulary():
    assert set(SCHEMA["$defs"]["move"]["enum"]) == set(MOVES)


def test_the_skill_names_every_field_and_the_schema_file():
    text = (SKILL / "SKILL.md").read_text()
    report = text[text.index("## Report"):]
    assert "report.schema.json" in report
    for field in SCHEMA["$defs"]["report"]["properties"]:
        assert f"`{field}`" in report, field
    for key in SCHEMA["$defs"]["release"]["properties"]:
        assert key in report, key


CHECK_FAILED = {
    **RESOLVED,
    "ontology_release": {"ols4": None, "ubergraph": None, "agree": None, "checked": "2026-12-16"},
    "notes": "oq release failed twice: IncompleteRead from the Ubergraph SPARQL endpoint",
}


@pytest.mark.parametrize("report", [RESOLVED, UNRESOLVED, OUTSIDE_UBERGRAPH, CHECK_FAILED],
                         ids=["resolved", "unresolved", "outside-ubergraph", "check-failed"])
def test_good_reports_validate(report):
    assert errors(report) == []


def _without(report, key):
    r = copy.deepcopy(report)
    r.pop(key)
    return r


@pytest.mark.parametrize("bad,why", [
    (_without(RESOLVED, "ontology_release"), "the release is required"),
    (_without(RESOLVED, "ontology"), "the ontology is required"),
    (_without(RESOLVED, "rejected"), "the audit trail is required"),
    ({**RESOLVED, "ontology_release": {"ols4": "2020-03-10"}}, "all four release keys"),
    ({**RESOLVED, "ontology_release": {**RESOLVED["ontology_release"], "checked": "today"}},
     "checked is a date"),
    ({**RESOLVED, "confidence": 0.9}, "no score or confidence"),
    ({**RESOLVED, "moves_used": ["lexical"]}, "moves are a closed vocabulary"),
    ({**RESOLVED, "moves_used": []}, "at least one move"),
    ({**RESOLVED, "curie": "UBERON 0000044"}, "a CURIE has a prefix and a colon"),
    ({**RESOLVED, "curie": None}, "resolved needs a CURIE"),
    ({**RESOLVED, "answered_by": None}, "resolved needs the answering move"),
    ({**UNRESOLVED, "curie": "UBERON:0001851"}, "unresolved has no CURIE"),
    ({**RESOLVED, "why_this_not_that": "  "}, "the Judge line is not blank"),
    ({**RESOLVED, "rejected": [{"curie": "HsapDv:0000049"}]}, "a rejection has a reason"),
    ({**RESOLVED, "schema_version": 1}, "schema_version is the string 1"),
    ({**RESOLVED, "ontology_release": {
        **RESOLVED["ontology_release"],
        "ols4": "http://purl.obolibrary.org/obo/uberon/releases/2026-11-05/uberon.owl"}},
     "a version, not the version IRI"),
    ({**OUTSIDE_UBERGRAPH, "unavailable": "common-ancestors: ehdaa2 is not in Ubergraph"},
     "unavailable is a list even with one entry"),
    ({**RESOLVED, "ontology": "UBERON"}, "the ontology as passed to -o"),
])
def test_bad_reports_fail(bad, why):
    assert errors(bad), why


def test_the_file_is_a_list_of_reports():
    assert list(V.iter_errors(RESOLVED)), "a bare object is not the file"
    assert not list(V.iter_errors([RESOLVED, UNRESOLVED]))


def test_the_curie_pattern_takes_every_prefix_the_cases_use():
    cases = json.loads((Path(__file__).parent / "cases-core.json").read_text())["cases"]
    curies = {c for case in cases for c in case.get("accepted") or []}
    pat = re.compile(SCHEMA["$defs"]["curie"]["pattern"])
    assert curies and all(pat.match(c) for c in curies)
