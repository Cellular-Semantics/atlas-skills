"""`oq check`: the report's shape, then every term it names. No network: the
checker runs against a stub lookup, and the OLS4 lookup against faked
connections."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
from test_transport import FakeResponse, fake  # noqa: F401  (fixture)

from onto_query import check, cli
from onto_query.check import NoSuchOntology, OLS4Lookup, Unavailable
from onto_query.transport import Transport

PLUGIN_SCHEMA = (Path(__file__).resolve().parents[3] / "plugins" / "onto-mapping" / "skills"
                 / "map-to-ontology" / "report.schema.json")

UB = {
    "UBERON:0001225": ("cortex of kidney", ["kidney cortex", "renal cortex"], True),
    "UBERON:0000956": ("cerebral cortex", ["pallium"], True),
    "UBERON:0001851": ("cortex", [], True),
    "UBERON:0016540": ("occipital cortex", [], True),
    "UBERON:0016530": ("parietal cortex", [], True),
    "CL:0000540": ("neuron", ["nerve cell"], False),
}
OBSOLETE = {"UBERON:0000000": ("obsolete processual entity", None),
            "UBERON:0000001": ("obsolete thing", "UBERON:0001225")}


class Stub:
    def __init__(self, down: set[str] = frozenset(), prefix_down=False):
        self.down, self.prefix_down, self.asked = down, prefix_down, []

    def prefix(self, ontology):
        if self.prefix_down:
            raise Unavailable("timed out")
        if ontology != "uberon":
            raise NoSuchOntology(ontology)
        return "UBERON"

    def term(self, ontology, curie):
        self.asked.append(curie)
        if ontology != "uberon":
            raise NoSuchOntology(ontology)
        if curie in self.down:
            raise Unavailable("timed out")
        if curie in UB:
            label, syn, defining = UB[curie]
            return {"label": label, "synonyms": syn, "obsolete": False,
                    "replaced_by": None, "defining": defining}
        if curie in OBSOLETE:
            label, repl = OBSOLETE[curie]
            return {"label": label, "synonyms": [], "obsolete": True,
                    "replaced_by": repl, "defining": True}
        return None


RELEASE = {"ols4": "2026-11-05", "ubergraph": "2026-10-01", "agree": False,
           "checked": "2026-12-17"}

GOOD = {
    "schema_version": "1", "id": "r1", "ontology": "uberon", "ontology_release": RELEASE,
    "curie": "UBERON:0001225", "label": "cortex of kidney", "unresolved": False,
    "input_read_as": "cortex, under the kidney", "moves_used": ["region"],
    "answered_by": "region", "why_this_not_that": "renal, not cerebral",
    "rejected": [{"curie": "UBERON:0000956", "label": "cerebral cortex", "reason": "brain"},
                 {"curie": "UBERON:0001851", "reason": "generic"}],
}
UNRESOLVED = {**GOOD, "id": "r2", "curie": None, "label": None, "unresolved": True,
              "answered_by": None, "why_this_not_that": "no unit given"}


def run(*recs, lookup=None):
    return check.check([copy.deepcopy(r) for r in recs], lookup or Stub())


def mutate(**kw):
    rec = copy.deepcopy(GOOD)
    rec.update(kw)
    return rec


# --- passes -------------------------------------------------------------------


def test_a_good_report_passes():
    assert run(GOOD, UNRESOLVED) == ([], [])


@pytest.mark.parametrize("label", ["Cortex of Kidney", "cortex  of kidney ", "CORTEX OF KIDNEY"])
def test_case_and_spacing_are_not_problems(label):
    assert run(mutate(label=label)) == ([], [])


def test_a_rival_without_a_label_is_only_looked_up():
    lookup = Stub()
    assert run(GOOD, lookup=lookup) == ([], [])
    assert "UBERON:0001851" in lookup.asked


def test_each_curie_is_looked_up_once():
    lookup = Stub()
    run(GOOD, {**GOOD, "id": "r3"}, lookup=lookup)
    assert sorted(lookup.asked) == sorted(set(lookup.asked))


# --- the answer ---------------------------------------------------------------


def test_a_made_up_curie_is_flagged():
    (p,), _ = run(mutate(curie="UBERON:9999999"))
    assert "UBERON:9999999 is not a term of uberon" in p and "never from memory" in p


def test_a_digit_off_curie_is_caught_by_its_label():
    (p,), _ = run(mutate(curie="UBERON:0016530", label="occipital cortex"))
    assert "UBERON:0016530 is 'parietal cortex'" in p and "different terms" in p


def test_a_synonym_as_label_is_named_as_such():
    (p,), _ = run(mutate(label="renal cortex"))
    assert "'renal cortex'" in p and "one of its synonyms" in p


def test_the_inputs_wording_as_label_is_flagged():
    (p,), _ = run(mutate(label="cortex"))
    assert "UBERON:0001225 is 'cortex of kidney'" in p


def test_an_imported_term_is_flagged_for_its_namespace():
    (p,), _ = run(mutate(curie="CL:0000540", label="neuron"))
    assert "not defined by uberon" in p and "UBERON:" in p and "CL:" in p


def test_a_foreign_prefix_is_flagged_even_if_ols4_calls_it_defining():
    UB["GO:0008150"] = ("biological_process", [], True)
    try:
        (p,), _ = run(mutate(curie="GO:0008150", label="biological_process"))
    finally:
        del UB["GO:0008150"]
    assert "not defined by uberon" in p


def test_an_obsolete_term_is_flagged_with_its_replacement():
    (p,), _ = run(mutate(curie="UBERON:0000001", label="obsolete thing"))
    assert "obsolete in uberon" in p and "replaced by UBERON:0001225" in p


def test_an_obsolete_term_without_replacement():
    (p,), _ = run(mutate(curie="UBERON:0000000", label="obsolete processual entity"))
    assert "Find the current term" in p


def test_an_unknown_ontology_is_flagged_once():
    probs, _ = run(mutate(ontology="uberonx"), mutate(id="r9", ontology="uberonx"))
    assert len(probs) == 1 and "'uberonx' is not an ontology OLS4 holds" in probs[0]


# --- the rivals -----------------------------------------------------------------


def test_a_made_up_rival_is_flagged():
    rec = mutate(rejected=[{"curie": "UBERON:7777777", "reason": "x"}])
    (p,), _ = run(rec)
    assert p.startswith("[0] (r1).rejected[0].curie UBERON:7777777 is not a term")


def test_a_rival_with_the_wrong_label_is_flagged():
    rec = mutate(rejected=[{"curie": "UBERON:0000956", "label": "renal cortex", "reason": "x"}])
    (p,), _ = run(rec)
    assert "rejected[0].label 'renal cortex': UBERON:0000956 is 'cerebral cortex'" in p


def test_the_answer_rejected_as_its_own_rival_is_flagged():
    rec = mutate(rejected=[{"curie": "UBERON:0001225", "reason": "x"}])
    (p,), _ = run(rec)
    assert "is the answer itself" in p


def test_an_obsolete_or_imported_rival_is_fine():
    rec = mutate(rejected=[{"curie": "UBERON:0000000", "reason": "obsolete"},
                           {"curie": "CL:0000540", "label": "neuron", "reason": "a cell"}])
    assert run(rec) == ([], [])


def test_rivals_of_an_unresolved_record_are_checked():
    rec = {**UNRESOLVED, "rejected": [{"curie": "UBERON:7777777", "reason": "x"}]}
    (p,), _ = run(rec)
    assert "UBERON:7777777 is not a term" in p


# --- shape ----------------------------------------------------------------------


def test_shape_problems_come_first_and_stop_the_lookups():
    lookup = Stub()
    probs, _ = run(mutate(curie=None), lookup=lookup)
    assert probs == ["[0] (r1).curie: must not be null when unresolved is false"]
    assert lookup.asked == []


def test_an_unresolved_record_with_a_curie_says_why():
    probs, _ = run({**UNRESOLVED, "curie": "UBERON:0001225"})
    assert probs == ["[0] (r2).curie: must be null when unresolved is true "
                     "(got 'UBERON:0001225')"]


def test_a_bare_object_is_not_a_report():
    probs, _ = check.check(copy.deepcopy(GOOD), Stub())
    assert probs and probs[0].startswith("(file):")


# --- unchecked is not a pass ------------------------------------------------------


def test_an_unreachable_lookup_is_unchecked_not_passed_or_failed():
    probs, unchecked = run(GOOD, lookup=Stub(down={"UBERON:0001225"}))
    assert probs == []
    assert unchecked == ["UBERON:0001225 in uberon: OLS4 unreachable (timed out); "
                         "existence and label unchecked"]


def test_a_prefix_lookup_that_fails_falls_back_on_defining():
    assert run(GOOD, lookup=Stub(prefix_down=True)) == ([], [])
    (p,), _ = run(mutate(curie="CL:0000540", label="neuron"), lookup=Stub(prefix_down=True))
    assert "not defined by uberon" in p


# --- the schema the package ships is the skill's ------------------------------------


@pytest.mark.skipif(not PLUGIN_SCHEMA.exists(), reason="outside the repo")
def test_the_shipped_schema_is_the_skills_schema():
    assert check.schema() == json.loads(PLUGIN_SCHEMA.read_text())


# --- the OLS4 lookup ----------------------------------------------------------------


TERM = {"label": "cortex of kidney", "synonyms": ["renal cortex"],
        "obo_synonym": [{"name": "cortex renalis", "scope": "hasExactSynonym"}],
        "is_obsolete": False, "term_replaced_by": None, "is_defining_ontology": True}


def ols(state, *bodies):
    for b in bodies:
        state["responses"].append(b if isinstance(b, (FakeResponse, Exception))
                                 else FakeResponse(body=json.dumps(b).encode()))


def lk():
    return OLS4Lookup(Transport(retries=2, backoff=0))


def test_ols4_term_reads_label_synonyms_and_flags(fake):  # noqa: F811
    ols(fake, {"_embedded": {"terms": [TERM]}})
    got = lk().term("uberon", "UBERON:0001225")
    assert got == {"label": "cortex of kidney",
                   "synonyms": ["cortex renalis", "renal cortex"],
                   "obsolete": False, "replaced_by": None, "defining": True}
    assert fake["urls"][0].endswith("/ontologies/uberon/terms?obo_id=UBERON%3A0001225")


def test_ols4_404_on_a_term_means_no_such_term_and_is_asked_once(fake):  # noqa: F811
    ols(fake, FakeResponse(status=404, body=b"{}"))
    assert lk().term("uberon", "UBERON:9999999") is None
    assert len(fake["log"]) == 1


def test_ols4_empty_result_means_no_such_term(fake):  # noqa: F811
    ols(fake, {"page": {"totalElements": 0}})
    assert lk().term("uberon", "UBERON:9999999") is None


def test_ols4_404_on_the_ontology_means_no_such_ontology(fake):  # noqa: F811
    ols(fake, FakeResponse(status=404, body=b"{}"))
    with pytest.raises(NoSuchOntology):
        lk().prefix("uberonx")


def test_ols4_down_is_unavailable(fake):  # noqa: F811
    ols(fake, *[FakeResponse(status=503, body=b"")] * 3)
    with pytest.raises(Unavailable):
        lk().term("uberon", "UBERON:0001225")


def test_ols4_prefix_is_cached(fake):  # noqa: F811
    ols(fake, {"config": {"preferredPrefix": "UBERON"}})
    look = lk()
    assert look.prefix("uberon") == look.prefix("uberon") == "UBERON"
    assert len(fake["log"]) == 1


# --- the command -----------------------------------------------------------------------


@pytest.fixture
def stubbed(monkeypatch):
    monkeypatch.setattr(check, "OLS4Lookup", lambda *a, **k: Stub())


def write(tmp_path, recs, name="result.mapping.json"):
    p = tmp_path / name
    p.write_text(json.dumps(recs) if not isinstance(recs, str) else recs)
    return p


def test_cli_pass(tmp_path, stubbed, capsys):
    p = write(tmp_path, [GOOD])
    assert cli.main(["check", str(p)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["command"] == "check" and out["result"]["files"][0]["verdict"] == "checked"


def test_cli_problems_exit_2_with_the_header(tmp_path, stubbed, capsys):
    p = write(tmp_path, [mutate(label="renal cortex")])
    assert cli.main(["check", str(p)]) == 2
    err = capsys.readouterr().err
    assert f"{p}: 1 problem(s)\n  [0] (r1).label 'renal cortex'" in err


def test_cli_not_json_is_a_problem(tmp_path, stubbed, capsys):
    p = write(tmp_path, "[{")
    assert cli.main(["check", str(p)]) == 2
    assert f"{p}: 1 problem(s)" in capsys.readouterr().err


def test_cli_unchecked_is_said_on_stderr(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(check, "OLS4Lookup", lambda *a, **k: Stub(down={"UBERON:0001225"}))
    p = write(tmp_path, [GOOD])
    assert cli.main(["check", str(p)]) == 0
    io = capsys.readouterr()
    assert "UNCHECKED UBERON:0001225" in io.err
    assert json.loads(io.out)["result"]["files"][0]["verdict"] == "not fully checked"

