"""BioStudies / ArrayExpress (E-MTAB-nnnn): file list from the BioStudies API."""

from __future__ import annotations

from typing import Any

import httpx

from ..common import EXIT_BAD_INPUT, Blocker, file_entry, listing

API = "https://www.ebi.ac.uk/biostudies/api/v1/studies"
PAGE = 100


def landing_url(accession: str) -> str:
    return f"https://www.ebi.ac.uk/biostudies/arrayexpress/studies/{accession}"


def parse_files(
    accession: str, info: dict[str, Any], files_json: dict[str, Any] | list[Any]
) -> dict[str, Any]:
    """`info` is /info (http link), `files_json` is /files ({"items": [...]})."""
    http = (info.get("httpLink") or "").rstrip("/")
    items = files_json.get("items", []) if isinstance(files_json, dict) else files_json
    out = []
    for it in items:
        if (
            str(it.get("isDirectory", "false")).lower() == "true"
            or it.get("type") == "directory"
        ):
            continue
        path = it.get("path") or it.get("Name")
        if not path:
            continue
        out.append(
            file_entry(
                path.rsplit("/", 1)[-1],
                f"{http}/Files/{path}" if http else "",
                it.get("Size"),
                section=it.get("Section"),
                description=it.get("Description"),
            )
        )
    notes = []
    if info.get("hasZippedFolders"):
        notes.append("the study also has zipped folders not listed here")
    return listing(accession, "biostudies", "dataset", landing_url(accession), out, [], notes)


def list_biostudies(accession: str, client: httpx.Client) -> dict[str, Any]:
    r = client.get(f"{API}/{accession}/info")
    if r.status_code == 404:
        raise Blocker("not_found", f"No BioStudies study {accession}", EXIT_BAD_INPUT)
    r.raise_for_status()
    info = r.json()
    items: list[dict[str, Any]] = []
    offset = 0
    while True:  # /files is paged (25 by default)
        f = client.get(f"{API}/{accession}/files", params={"offset": offset, "limit": PAGE})
        f.raise_for_status()
        body = f.json()
        page = body.get("items", [])
        items.extend(page)
        total = (body.get("pagination") or {}).get("total", len(items))
        offset += len(page)
        if not page or offset >= total:
            break
    return parse_files(accession, info, items)
