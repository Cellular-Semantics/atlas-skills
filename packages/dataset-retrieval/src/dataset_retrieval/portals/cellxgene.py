"""CELLxGENE Discover, through the curation API (collections and dataset versions)."""

from __future__ import annotations

import re
from typing import Any

import httpx

from ..common import EXIT_BAD_INPUT, Blocker, file_entry, listing

API = "https://api.cellxgene.cziscience.com/curation/v1"
UUID = r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"


def parse_identifier(text: str) -> tuple[str, str]:
    """(kind_hint, uuid) with kind_hint one of collection, dataset, unknown."""
    m = re.search(rf"/collections/({UUID})", text)
    if m:
        return "collection", m.group(1).lower()
    m = re.search(rf"/(?:e|d)/({UUID})", text)
    if m:
        return "dataset", m.group(1).lower()
    m = re.search(UUID, text)
    return ("unknown", m.group(0).lower()) if m else ("unknown", text)


def _dataset_files(ds: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for asset in ds.get("assets") or []:
        url = asset.get("url", "")
        name = (
            url.rsplit("/", 1)[-1]
            or f"{ds.get('dataset_id')}.{asset.get('filetype', '').lower()}"
        )
        entry = file_entry(
            name,
            url,
            asset.get("filesize"),
            dataset_id=ds.get("dataset_id"),
            dataset_title=ds.get("title"),
            cell_count=ds.get("cell_count"),
            organism=[o.get("label") for o in ds.get("organism") or []],
        )
        if asset.get("filetype") == "RAW_H5AD":
            entry["role_hint"] = "counts"
        out.append(entry)
    return out


def parse_collection(data: dict[str, Any]) -> dict[str, Any]:
    files: list[dict[str, Any]] = []
    for ds in data.get("datasets") or []:
        files.extend(_dataset_files(ds))
    cid = data.get("collection_id")
    return listing(
        cid or "",
        "cellxgene",
        "dataset",
        data.get("collection_url") or f"https://cellxgene.cziscience.com/collections/{cid}",
        files,
        [],
        [
            f"collection: {data.get('name')}",
            f"{len(data.get('datasets') or [])} datasets; each h5ad has the author counts in "
            "raw.X and a normalised X (check with `qc`)",
        ],
    )


def parse_dataset_versions(versions: list[dict[str, Any]], dataset_id: str) -> dict[str, Any]:
    if not versions:
        raise Blocker("not_found", f"No versions for dataset {dataset_id}", EXIT_BAD_INPUT)
    latest = max(versions, key=lambda v: v.get("published_at") or "")
    cid = latest.get("collection_id")
    return listing(
        dataset_id,
        "cellxgene",
        "dataset",
        f"https://cellxgene.cziscience.com/e/{dataset_id}.cxg/"
        if not cid
        else f"https://cellxgene.cziscience.com/collections/{cid}",
        _dataset_files(latest),
        [],
        [
            f"dataset: {latest.get('title')}",
            f"latest of {len(versions)} versions (dataset_version_id {latest.get('dataset_version_id')})",
        ],
    )


def list_cellxgene(text: str, client: httpx.Client) -> dict[str, Any]:
    hint, uid = parse_identifier(text)
    if hint in ("collection", "unknown"):
        r = client.get(f"{API}/collections/{uid}")
        if r.status_code == 200:
            return parse_collection(r.json())
        if hint == "collection":
            raise Blocker("not_found", f"No public CELLxGENE collection {uid}", EXIT_BAD_INPUT)
    r = client.get(f"{API}/datasets/{uid}/versions")
    if r.status_code == 200:
        return parse_dataset_versions(r.json(), uid)
    raise Blocker(
        "not_found",
        f"{uid} is neither a public CELLxGENE collection nor a dataset id",
        EXIT_BAD_INPUT,
    )
