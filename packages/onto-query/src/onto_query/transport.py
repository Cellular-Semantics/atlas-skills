"""HTTP transport for OLS4 and Ubergraph.

Kept deliberately small and dependency-free. Two things it exists to enforce:

- SPARQL goes out by POST, never GET. Ubergraph returns HTTP 403 when a GET URL
  grows long, which happens as soon as a VALUES block carries a hundred CURIEs.
- OLS4 latency is erratic (measured 0.96-28s on identical calls), so every
  request gets a generous timeout and a bounded retry.
- Requests go out over http.client with keep-alive, never `Connection: close`.
  urllib.request adds `Connection: close` to every request and cannot be told
  not to. Behind a CONNECT proxy that tears the tunnel down as soon as the
  server closes its side (Claude Code's eval sandbox proxy does), a response
  the server closes after sending arrives cut off after its first chunk:
  Ubergraph's first chunk is 3922 bytes, so `named_graphs()` and every larger
  SPARQL result came back truncated. Measured in the sandbox, 10 tries each:
  without the header curl, wget and a raw tunnel read 10/10 whole; with it,
  0-2/10. The connection is closed by us once the body is read.
"""

from __future__ import annotations

import base64
import http.client
import json
import ssl
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

OLS4_BASE = "https://www.ebi.ac.uk/ols4/api"
OLS4_SEARCH = f"{OLS4_BASE}/search"
UBERGRAPH_SPARQL = "https://ubergraph.apps.renci.org/sparql"

USER_AGENT = "onto-query/0.5.0"


class TransportError(RuntimeError):
    """A request failed after retries."""


class HTTPStatusError(Exception):
    """The server answered with an error status. Retried like a network error."""

    def __init__(self, status: int, reason: str):
        super().__init__(f"HTTP Error {status}: {reason}")
        self.status = status


#: Raised by one attempt and worth another: network errors, timeouts, a body
#: cut off mid-stream (http.client.IncompleteRead), and error statuses.
RETRYABLE = (OSError, TimeoutError, http.client.HTTPException, HTTPStatusError)

_REDIRECTS = {301, 302, 303, 307, 308}
_MAX_REDIRECTS = 5


def proxy_for(url: str) -> urllib.parse.SplitResult | None:
    """The proxy to tunnel through for this URL, as urllib would choose it:
    $HTTPS_PROXY (and the platform's settings), minus $NO_PROXY."""
    u = urllib.parse.urlsplit(url)
    if urllib.request.proxy_bypass(u.hostname or ""):
        return None
    p = urllib.request.getproxies().get(u.scheme)
    if not p:
        return None
    if "://" not in p:
        p = "http://" + p
    return urllib.parse.urlsplit(p)


def _connection(url: str, timeout: float) -> http.client.HTTPSConnection:
    u = urllib.parse.urlsplit(url)
    if u.scheme != "https":
        raise ValueError(f"only https URLs are supported: {url}")
    host, port = u.hostname, u.port or 443
    ctx = ssl.create_default_context()
    proxy = proxy_for(url)
    if proxy is None:
        return http.client.HTTPSConnection(host, port, timeout=timeout, context=ctx)
    if proxy.scheme != "http":
        raise ValueError(f"only http:// proxies are supported, not {proxy.scheme}://")
    conn = http.client.HTTPSConnection(proxy.hostname, proxy.port or 8080, timeout=timeout, context=ctx)
    headers = {}
    if proxy.username is not None:
        cred = f"{urllib.parse.unquote(proxy.username)}:{urllib.parse.unquote(proxy.password or '')}"
        headers["Proxy-Authorization"] = "Basic " + base64.b64encode(cred.encode()).decode()
    conn.set_tunnel(host, port, headers=headers)
    return conn


@dataclass
class Transport:
    """Performs the network calls. Swap for a replaying stub in tests."""

    timeout: float = 90.0
    retries: int = 2
    backoff: float = 2.0
    calls: list[dict] = field(default_factory=list, repr=False)

    def _once(self, method: str, url: str, headers: dict[str, str], body: bytes | None) -> bytes:
        """One attempt, following redirects. Keep-alive: no `Connection: close`."""
        for _ in range(_MAX_REDIRECTS + 1):
            u = urllib.parse.urlsplit(url)
            path = (u.path or "/") + (f"?{u.query}" if u.query else "")
            conn = _connection(url, self.timeout)
            try:
                conn.request(method, path, body=body, headers=headers)
                r = conn.getresponse()
                data = r.read()
                location = r.getheader("Location")
            finally:
                conn.close()
            if r.status in _REDIRECTS and location:
                url = urllib.parse.urljoin(url, location)
                if r.status in (301, 302, 303):
                    method, body = "GET", None
                continue
            if r.status >= 400:
                raise HTTPStatusError(r.status, r.reason)
            return data
        raise HTTPStatusError(r.status, f"more than {_MAX_REDIRECTS} redirects")

    def _request(
        self, method: str, url: str, headers: dict[str, str], body: bytes | None = None
    ) -> bytes:
        headers = {"User-Agent": USER_AGENT, **headers}
        last: Exception | None = None
        for attempt in range(self.retries + 1):
            try:
                return self._once(method, url, headers, body)
            except RETRYABLE as exc:
                last = exc
                if isinstance(exc, HTTPStatusError) and exc.status == 404:
                    break  # an answer, not a fault: asking again changes nothing
                if attempt < self.retries:
                    time.sleep(self.backoff * (attempt + 1))
        raise TransportError(f"{url}: {last}") from last

    def _get_json(self, url: str) -> dict:
        return json.loads(self._request("GET", url, {"Accept": "application/json"}))

    def ols4_search(self, params: dict[str, str]) -> dict:
        url = OLS4_SEARCH + "?" + urllib.parse.urlencode(params)
        self.calls.append({"backend": "ols4", "params": dict(params)})
        return self._get_json(url)

    def ols4_ontology(self, ontology: str) -> dict:
        """Per-ontology OLS4 config: which properties count as label, synonym
        and definition for this ontology. Not uniform -- EFO declares
        efo:alternative_term alongside hasExactSynonym, while most OBO
        ontologies leave it empty and take OLS4's defaults."""
        url = f"{OLS4_BASE}/ontologies/{urllib.parse.quote(ontology)}"
        self.calls.append({"backend": "ols4", "ontology": ontology})
        return self._get_json(url)

    def ols4_term(self, ontology: str, curie: str) -> dict | None:
        """v1 term record for one CURIE in one ontology: label, synonyms,
        ``is_obsolete``, ``term_replaced_by``, ``is_defining_ontology``. None
        when the ontology has no such term (OLS4 answers 404, or 200 with no terms)."""
        qs = urllib.parse.urlencode({"obo_id": curie})
        url = f"{OLS4_BASE}/ontologies/{urllib.parse.quote(ontology)}/terms?{qs}"
        self.calls.append({"backend": "ols4", "ontology": ontology, "obo_id": curie})
        try:
            doc = self._get_json(url)
        except TransportError as exc:
            # 404 here is OLS4's "no such term"; a missing ontology also 404s,
            # so callers ask ols4_ontology first to tell the two apart.
            if isinstance(exc.__cause__, HTTPStatusError) and exc.__cause__.status == 404:
                return None
            raise
        terms = (doc.get("_embedded") or {}).get("terms") or []
        return terms[0] if terms else None

    def ols4_v2_class(self, ontology: str, iri: str) -> dict:
        """v2 entity record. Carries `linkedEntities`, which is where OLS4
        resolves every referenced CURIE -- xrefs included -- to a label, a
        defining ontology, a resolvable URL and the registry that supplied it.
        The v1 API has no equivalent."""
        # v2 wants the IRI double-encoded in the path.
        enc = urllib.parse.quote(urllib.parse.quote(iri, safe=""), safe="")
        url = f"{OLS4_BASE}/v2/ontologies/{urllib.parse.quote(ontology)}/classes/{enc}"
        self.calls.append({"backend": "ols4-v2", "ontology": ontology, "iri": iri})
        return self._get_json(url)

    def ols4_graph(self, ontology: str, iri: str) -> dict:
        """v1 term graph: the one-hop neighbourhood as nodes and labelled edges.

        Works for any ontology OLS4 holds, including the ~240 that Ubergraph
        does not, so it is the route to relations for those. Note the IRI is
        double-encoded in the path; single-encoding returns HTTP 400.
        """
        enc = urllib.parse.quote(urllib.parse.quote(iri, safe=""), safe="")
        url = f"{OLS4_BASE}/ontologies/{urllib.parse.quote(ontology)}/terms/{enc}/graph"
        self.calls.append({"backend": "ols4-graph", "ontology": ontology, "iri": iri})
        return self._get_json(url)

    def ols4_hierarchy(
        self, ontology: str, iri: str, relation: str, size: int = 1000, page: int = 0
    ) -> dict:
        """One page of a v1 hierarchy sub-resource.

        `relation` is one of ancestors, descendants, parents, children, or their
        hierarchical* forms. `size` is capped at 1000 by the server; asking for
        more is silently clamped. The IRI is double-encoded, as everywhere under
        /terms/.
        """
        enc = urllib.parse.quote(urllib.parse.quote(iri, safe=""), safe="")
        qs = urllib.parse.urlencode({"size": size, "page": page})
        url = f"{OLS4_BASE}/ontologies/{urllib.parse.quote(ontology)}/terms/{enc}/{relation}?{qs}"
        self.calls.append(
            {
                "backend": "ols4-hierarchy",
                "ontology": ontology,
                "iri": iri,
                "relation": relation,
                "page": page,
            }
        )
        return self._get_json(url)

    def sparql(self, query: str) -> dict:
        body = urllib.parse.urlencode({"query": query}).encode()
        self.calls.append({"backend": "ubergraph", "query": query})
        return json.loads(
            self._request(
                "POST",  # a long VALUES block 403s over GET
                UBERGRAPH_SPARQL,
                {
                    "Accept": "application/sparql-results+json",
                    "Content-Type": "application/x-www-form-urlencoded",
                },
                body,
            )
        )


def sparql_rows(result: dict) -> list[dict[str, str]]:
    """Flatten a SPARQL JSON result to a list of {var: value}."""
    return [
        {k: v["value"] for k, v in binding.items()}
        for binding in result.get("results", {}).get("bindings", [])
    ]
