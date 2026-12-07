"""Broad Institute Single Cell Portal: public study metadata. Downloads need sign-in."""

from __future__ import annotations

from typing import Any

import httpx

from ..common import EXIT_BAD_INPUT, Blocker, file_entry, listing

API = "https://singlecell.broadinstitute.org/single_cell/api/v1/site/studies"


def landing_url(accession: str) -> str:
    return f"https://singlecell.broadinstitute.org/single_cell/study/{accession}"


def parse_study(accession: str, data: dict[str, Any]) -> dict[str, Any]:
    files = []
    for f in data.get("study_files") or []:
        name = f.get("name") or ""
        bucket = f.get("bucket_location") or ""
        if "." not in name and "." in bucket:
            name = bucket
        files.append(
            file_entry(
                name,
                f.get("download_url") or "",
                f.get("upload_file_size"),
                scp_file_type=f.get("file_type"),
                description=f.get("description"),
                blocker="login_required",
            )
        )
    notes = [f"study: {(data.get('name') or '').strip()}"]
    if data.get("cell_count") is not None:
        notes.append(f"cell_count {data['cell_count']}, gene_count {data.get('gene_count')}")
    if not data.get("public", True):
        notes.append("study is not public")
    return listing(
        accession,
        "scp",
        "dataset",
        landing_url(accession),
        files,
        [
            {
                "code": "login_required",
                "message": "Single Cell Portal downloads need a signed-in session; "
                "ask the user to download the files and give the local paths",
            }
        ],
        notes,
    )


def list_scp(accession: str, client: httpx.Client) -> dict[str, Any]:
    r = client.get(f"{API}/{accession}")
    if r.status_code in (403, 404):
        raise Blocker(
            "not_found",
            f"Single Cell Portal study {accession} not found or not public",
            EXIT_BAD_INPUT,
        )
    r.raise_for_status()
    return parse_study(accession, r.json())
