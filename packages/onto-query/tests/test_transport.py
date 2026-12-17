"""The transport: keep-alive over http.client, through a CONNECT proxy when one
is set, with a bounded retry. No network: connections are faked, and the proxy
tests only build a connection, which does not connect until a request is sent."""

from __future__ import annotations

import base64
import http.client

import pytest

from onto_query import transport
from onto_query.transport import Transport, TransportError

OK_JSON = b'{"head": {"vars": []}, "results": {"bindings": []}}'


class FakeResponse:
    def __init__(self, status=200, body=OK_JSON, headers=None, cut=False):
        self.status, self.reason, self._body, self._headers, self._cut = status, "Reason", body, headers or {}, cut

    def read(self):
        if self._cut:
            raise http.client.IncompleteRead(self._body[:3922])
        return self._body

    def getheader(self, name, default=None):
        return self._headers.get(name, default)


class FakeConn:
    """Replays queued responses and records every request."""

    def __init__(self, responses, log):
        self.responses, self.log, self.closed = responses, log, False

    def request(self, method, path, body=None, headers=None):
        self.log.append({"method": method, "path": path, "body": body, "headers": dict(headers or {})})

    def getresponse(self):
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r

    def close(self):
        self.closed = True


@pytest.fixture
def fake(monkeypatch):
    state = {"responses": [], "log": [], "urls": [], "conns": []}

    def connection(url, timeout):
        state["urls"].append(url)
        c = FakeConn(state["responses"], state["log"])
        state["conns"].append(c)
        return c

    monkeypatch.setattr(transport, "_connection", connection)
    return state


def t():
    return Transport(retries=2, backoff=0)


# --- the header that caused the cut-off ---------------------------------------


def test_no_connection_close_header_is_sent(fake):
    """urllib sent `Connection: close` on every request; behind the eval
    sandbox's proxy that cut Ubergraph responses off after their first chunk."""
    fake["responses"] += [FakeResponse(), FakeResponse(body=b"{}")]
    t().sparql("ASK {}")
    t().ols4_ontology("uberon")
    for req in fake["log"]:
        assert not any(k.lower() == "connection" for k in req["headers"]), req["headers"]


def test_sparql_is_a_form_post(fake):
    fake["responses"].append(FakeResponse())
    t().sparql("SELECT * WHERE { ?s ?p ?o } LIMIT 1")
    req = fake["log"][0]
    assert req["method"] == "POST" and req["path"] == "/sparql"
    assert req["headers"]["Content-Type"] == "application/x-www-form-urlencoded"
    assert req["body"].startswith(b"query=SELECT")
    assert req["headers"]["User-Agent"].startswith("onto-query/")


def test_ols4_get_keeps_the_query_string(fake):
    fake["responses"].append(FakeResponse(body=b'{"response": {}}'))
    t().ols4_search({"q": "kidney cortex", "ontology": "uberon"})
    req = fake["log"][0]
    assert req["method"] == "GET" and req["body"] is None
    assert req["path"] == "/ols4/api/search?q=kidney+cortex&ontology=uberon"


def test_the_connection_is_closed_after_the_body_is_read(fake):
    fake["responses"].append(FakeResponse())
    t().sparql("ASK {}")
    assert fake["conns"][0].closed


# --- retry -------------------------------------------------------------------------


def test_a_cut_off_body_is_retried_then_wrapped(fake):
    fake["responses"] += [FakeResponse(cut=True)] * 3
    with pytest.raises(TransportError, match="IncompleteRead"):
        t().sparql("ASK {}")
    assert len(fake["log"]) == 3


def test_a_cut_off_body_then_success_returns(fake):
    fake["responses"] += [FakeResponse(cut=True), FakeResponse()]
    assert t().sparql("ASK {}")["results"]["bindings"] == []


def test_an_error_status_is_retried_then_names_the_status(fake):
    fake["responses"] += [FakeResponse(status=403)] * 3
    with pytest.raises(TransportError, match="HTTP Error 403"):
        t().sparql("ASK {}")
    assert len(fake["log"]) == 3


def test_a_network_error_is_retried(fake):
    fake["responses"] += [ConnectionResetError("reset"), FakeResponse()]
    assert t().sparql("ASK {}")["results"]["bindings"] == []


# --- redirects -----------------------------------------------------------------


def test_a_redirect_is_followed(fake):
    fake["responses"] += [FakeResponse(status=301, body=b"", headers={"Location": "/ols4/api/ontologies/uberon/"}),
                          FakeResponse(body=b'{"ontologyId": "uberon"}')]
    assert t().ols4_ontology("uberon") == {"ontologyId": "uberon"}
    assert fake["urls"][1] == "https://www.ebi.ac.uk/ols4/api/ontologies/uberon/"


def test_a_redirect_loop_gives_up(fake):
    fake["responses"] += [FakeResponse(status=302, body=b"", headers={"Location": "/x"})] * 20
    with pytest.raises(TransportError, match="redirects"):
        Transport(retries=0).ols4_ontology("uberon")


# --- proxy ---------------------------------------------------------------------


@pytest.fixture
def no_proxy_env(monkeypatch):
    for k in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy",
              "NO_PROXY", "no_proxy"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(transport.urllib.request, "getproxies",
                        lambda: transport.urllib.request.getproxies_environment())
    monkeypatch.setattr(transport.urllib.request, "proxy_bypass",
                        lambda host: transport.urllib.request.proxy_bypass_environment(host))
    return monkeypatch


def test_direct_when_no_proxy_is_set(no_proxy_env):
    c = transport._connection(transport.UBERGRAPH_SPARQL, 5)
    assert (c.host, c.port) == ("ubergraph.apps.renci.org", 443)
    assert c._tunnel_host is None


def test_tunnels_through_https_proxy_with_its_login(no_proxy_env):
    no_proxy_env.setenv("HTTPS_PROXY", "http://us%40er:p%3Ass@127.0.0.1:49860")
    c = transport._connection(transport.UBERGRAPH_SPARQL, 5)
    assert (c.host, c.port) == ("127.0.0.1", 49860)
    assert (c._tunnel_host, c._tunnel_port) == ("ubergraph.apps.renci.org", 443)
    auth = c._tunnel_headers["Proxy-Authorization"]
    assert base64.b64decode(auth.split()[1]).decode() == "us@er:p:ss"


def test_a_proxy_without_a_login_sends_no_proxy_authorization(no_proxy_env):
    no_proxy_env.setenv("HTTPS_PROXY", "http://127.0.0.1:3128")
    c = transport._connection(transport.UBERGRAPH_SPARQL, 5)
    assert c._tunnel_host == "ubergraph.apps.renci.org"
    assert "Proxy-Authorization" not in c._tunnel_headers


def test_no_proxy_is_honoured(no_proxy_env):
    no_proxy_env.setenv("HTTPS_PROXY", "http://127.0.0.1:3128")
    no_proxy_env.setenv("NO_PROXY", "ubergraph.apps.renci.org")
    c = transport._connection(transport.UBERGRAPH_SPARQL, 5)
    assert c.host == "ubergraph.apps.renci.org" and c._tunnel_host is None


def test_only_https_targets(no_proxy_env):
    with pytest.raises(ValueError):
        transport._connection("http://example.org/", 5)
