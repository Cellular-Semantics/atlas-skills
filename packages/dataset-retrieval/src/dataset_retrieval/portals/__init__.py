"""Portal dispatch: recognise an identifier and list the files behind it."""

from __future__ import annotations

import re
from dataclasses import dataclass

import httpx

from ..common import EXIT_BAD_INPUT, EXIT_NETWORK, Blocker, make_client
from . import abc as abc_portal
from . import biostudies, cellxgene, direct, geo, manual, scp


@dataclass
class Identified:
    portal: str  # geo cellxgene biostudies scp abc nemo bil url
    ref: str  # normalised accession / id / prefix / url


_GEO = re.compile(r"\b(GSE\d+)\b", re.IGNORECASE)
_BIOSTUDIES = re.compile(r"\b(E-[A-Z]{3,5}-\d+)\b", re.IGNORECASE)
_SCP = re.compile(r"\b(SCP\d+)\b", re.IGNORECASE)
_ABC_HOST = "allen-brain-cell-atlas"
_UUID = re.compile(cellxgene.UUID)


def _abc_prefix_from_url(url: str) -> tuple[str, bool]:
    """(key-or-prefix, is_prefix) for a URL on the ABC bucket."""
    path = re.sub(r"^https?://[^/]+/", "", url).split("?")[0]
    path = re.sub(rf"^{_ABC_HOST}/", "", path)
    last = path.rsplit("/", 1)[-1]
    is_prefix = path == "" or path.endswith("/") or "." not in last
    if is_prefix and path and not path.endswith("/"):
        path += "/"
    return path, is_prefix


def identify(text: str) -> Identified | None:
    s = text.strip()
    low = s.lower()
    if abc_portal.is_taxonomy_id(s):
        return Identified("abc_taxonomy", s)
    if low.startswith("abc:"):
        return Identified("abc", s[4:])
    if low.startswith("s3://" + _ABC_HOST):
        return Identified("abc", re.sub(rf"^s3://{_ABC_HOST}/?", "", s))
    if low.startswith("nemo:") or manual.NEMO_RE.match(s) or "nemoarchive.org" in low:
        return Identified("nemo", s)
    if low.startswith("bil:") or "brainimagelibrary.org" in low:
        return Identified("bil", s)
    is_url = low.startswith(("http://", "https://"))
    if is_url and _ABC_HOST in low:
        return Identified("abc_url", s)
    if "cellxgene.cziscience.com" in low:
        return Identified("cellxgene", s)
    if is_url and "ncbi.nlm.nih.gov" in low and (m := _GEO.search(s)):
        return Identified("geo", m.group(1).upper())
    if is_url and "singlecell.broadinstitute.org" in low and (m := _SCP.search(s)):
        return Identified("scp", m.group(1).upper())
    if is_url and ("ebi.ac.uk" in low) and (m := _BIOSTUDIES.search(s)):
        return Identified("biostudies", m.group(1).upper())
    if is_url:
        return Identified("url", s)
    if re.fullmatch(r"GSE\d+", s, re.IGNORECASE):
        return Identified("geo", s.upper())
    if re.fullmatch(r"E-[A-Z]{3,5}-\d+", s, re.IGNORECASE):
        return Identified("biostudies", s.upper())
    if re.fullmatch(r"SCP\d+", s, re.IGNORECASE):
        return Identified("scp", s.upper())
    if _UUID.fullmatch(s):
        return Identified("cellxgene", s)
    return None


def list_files(identifier: str, client: httpx.Client | None = None) -> dict:
    ident = identify(identifier)
    if ident is None:
        raise Blocker(
            "unrecognised_identifier",
            f"Not a GEO/CELLxGENE/BioStudies/SCP/ABC/NeMO/BIL identifier or an http(s) URL: "
            f"{identifier!r}",
            EXIT_BAD_INPUT,
        )
    own = client is None
    client = client or make_client()
    try:
        match ident.portal:
            case "abc_taxonomy":
                return abc_portal.taxonomy_reference(ident.ref)
            case "nemo":
                return manual.nemo(ident.ref)
            case "bil":
                return manual.bil(ident.ref)
            case "geo":
                return geo.list_geo(ident.ref, client)
            case "cellxgene":
                return cellxgene.list_cellxgene(ident.ref, client)
            case "biostudies":
                return biostudies.list_biostudies(ident.ref, client)
            case "scp":
                return scp.list_scp(ident.ref, client)
            case "abc":
                return abc_portal.list_prefix(ident.ref, client)
            case "abc_url":
                key, is_prefix = _abc_prefix_from_url(ident.ref)
                if is_prefix:
                    return abc_portal.list_prefix(key, client)
                return direct.list_url(ident.ref, client)
            case _:
                return direct.list_url(ident.ref, client)
    except httpx.HTTPStatusError as exc:
        raise Blocker(
            "network_error",
            f"{exc.request.url} answered {exc.response.status_code}",
            EXIT_NETWORK,
        ) from exc
    except httpx.HTTPError as exc:
        raise Blocker(
            "network_error", f"{exc.__class__.__name__}: {exc}", EXIT_NETWORK
        ) from exc
    finally:
        if own:
            client.close()
