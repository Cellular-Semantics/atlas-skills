"""`oq release` when a backend fails: the other backend's answer survives, the
failure is named, and nothing is cached. No network."""

from __future__ import annotations

import datetime as dt
import http.client
import urllib.request

import pytest

from onto_query import releases
from onto_query.transport import Transport, TransportError

TODAY = dt.date(2026, 12, 17)
OLS4_DOC = {"ontologyId": "uberon", "loaded": "2026-11-06",
            "config": {"version": "2026-11-05",
                       "versionIri": "http://purl.obolibrary.org/obo/uberon/releases/2026-11-05/uberon.owl"}}
GRAPHS = {"head": {"vars": ["g"]}, "results": {"bindings": [
    {"g": {"type": "uri", "value": "http://reasoner.renci.org/ontology/uberon.owl"}}]}}
HEADER = {"head": {"vars": ["info", "viri"]}, "results": {"bindings": [
    {"info": {"type": "literal", "value": "2026-10-01"}}]}}


class Stub:
    """Answers like the backends, or fails the ones it is told to."""

    def __init__(self, fail=()):
        self.fail = set(fail)
        self.calls: list[str] = []

    def ols4_ontology(self, ontology):
        self.calls.append("ols4")
        if "ols4" in self.fail:
            raise TransportError("https://www.ebi.ac.uk/ols4/api/ontologies/uberon: timed out")
        return OLS4_DOC

    def sparql(self, query):
        self.calls.append("ubergraph")
        if "ubergraph" in self.fail:
            raise TransportError("https://ubergraph.apps.renci.org/sparql: IncompleteRead(0 bytes read)")
        return GRAPHS if "DISTINCT ?g" in query else HEADER


def run(tmp_path, stub, **kw):
    return releases.check(stub, "uberon", cache_path=tmp_path / "r.json", today=TODAY, **kw)


def test_both_backends_answer(tmp_path):
    r = run(tmp_path, Stub())
    assert (r["ols4"]["version"], r["ubergraph"]["version"], r["agree"]) == ("2026-11-05", "2026-10-01", False)
    assert "error" not in r["ols4"] and "error" not in r["ubergraph"]
    assert (tmp_path / "r.json").exists()


def test_ubergraph_failing_keeps_the_ols4_version(tmp_path):
    r = run(tmp_path, Stub(fail={"ubergraph"}))
    assert r["ols4"]["version"] == "2026-11-05"
    assert r["ubergraph"]["version"] is None
    assert r["ubergraph"]["present"] is None
    assert "IncompleteRead" in r["ubergraph"]["error"]
    assert r["agree"] is None
    assert any("Ubergraph could not be reached" in w for w in r["warnings"])
    # unknown is not absent
    assert not any("not in Ubergraph" in w for w in r["warnings"])


def test_ols4_failing_keeps_the_ubergraph_version(tmp_path):
    r = run(tmp_path, Stub(fail={"ols4"}))
    assert r["ubergraph"]["version"] == "2026-10-01"
    assert r["ols4"]["present"] is None and r["agree"] is None
    assert any("OLS4 could not be reached" in w for w in r["warnings"])
    assert not any("not in OLS4" in w for w in r["warnings"])


def test_both_failing_still_returns(tmp_path):
    r = run(tmp_path, Stub(fail={"ols4", "ubergraph"}))
    assert r["ols4"]["version"] is None and r["ubergraph"]["version"] is None
    assert r["agree"] is None and r["checked"] == TODAY.isoformat()


def test_a_failed_check_is_not_cached(tmp_path):
    run(tmp_path, Stub(fail={"ubergraph"}))
    assert not (tmp_path / "r.json").exists()
    stub = Stub()
    r = run(tmp_path, stub)
    assert r["from_cache"] is False and "ubergraph" in stub.calls
    assert r["ubergraph"]["version"] == "2026-10-01"


def test_a_failed_backend_is_not_reported_as_a_release_change(tmp_path):
    run(tmp_path, Stub())
    r = run(tmp_path, Stub(fail={"ubergraph"}), refresh=True)
    assert r["previous"]["changed"] is None
    assert not any("release changed" in w for w in r["warnings"])


def test_an_absent_ontology_is_still_reported_as_absent(tmp_path):
    stub = Stub()
    stub.sparql = lambda q: {"head": {"vars": ["g"]}, "results": {"bindings": []}}
    r = run(tmp_path, stub)
    assert r["ubergraph"]["present"] is False and "error" not in r["ubergraph"]
    assert any("not in Ubergraph" in w for w in r["warnings"])


class _CutOff:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        raise http.client.IncompleteRead(b"")


def test_a_cut_off_body_is_retried_then_wrapped(monkeypatch):
    attempts = []

    def urlopen(req, timeout):
        attempts.append(req.full_url)
        return _CutOff()

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    t = Transport(retries=2, backoff=0)
    with pytest.raises(TransportError, match="IncompleteRead"):
        t.sparql("SELECT * WHERE { ?s ?p ?o } LIMIT 1")
    assert len(attempts) == 3


def test_a_cut_off_body_then_success_returns(monkeypatch):
    replies = iter([_CutOff(), None])

    class _Ok(_CutOff):
        def read(self):
            return b'{"head": {"vars": []}, "results": {"bindings": []}}'

    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout: next(replies) or _Ok())
    assert Transport(retries=2, backoff=0).sparql("ASK {}")["results"]["bindings"] == []
