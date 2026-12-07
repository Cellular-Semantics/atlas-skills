"""A plain http(s) URL to a file: one entry, size from a HEAD request."""

from __future__ import annotations

from typing import Any

import httpx

from ..common import file_entry, filename_from_url, listing


def list_url(url: str, client: httpx.Client) -> dict[str, Any]:
    name = filename_from_url(url)
    size = None
    notes = []
    try:
        r = client.head(url)
        cl = r.headers.get("content-length")
        if r.status_code < 400 and cl and cl.isdigit():
            size = int(cl)
        else:
            notes.append(f"HEAD gave no size (status {r.status_code})")
    except httpx.HTTPError as exc:
        notes.append(f"HEAD failed: {exc.__class__.__name__}")
    return listing(url, "url", "dataset", url, [file_entry(name, url, size)], [], notes)
