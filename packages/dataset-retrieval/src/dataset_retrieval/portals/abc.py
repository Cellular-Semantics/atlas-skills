"""Allen Brain Cell Atlas: S3 bucket listing, and recognition of taxonomy ids."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from typing import Any
from urllib.parse import quote

import httpx

from ..common import file_entry, listing

BUCKET_URL = "https://allen-brain-cell-atlas.s3.us-west-2.amazonaws.com/"
TAXONOMY_RE = re.compile(r"^CCN\d{8}$")
_NS = {"s3": "http://s3.amazonaws.com/doc/2006-03-01/"}


def is_taxonomy_id(text: str) -> bool:
    return bool(TAXONOMY_RE.match(text.strip()))


def taxonomy_reference(taxonomy_id: str) -> dict[str, Any]:
    return listing(
        taxonomy_id,
        "abc",
        "taxonomy_reference",
        None,
        [],
        [],
        [
            "an Allen Institute taxonomy id (a reference classification such as the one used by "
            "MapMyCells), not a dataset; there are no files to retrieve"
        ],
    )


def parse_listing(xml_text: str) -> tuple[list[dict[str, Any]], list[str], str | None]:
    """(file entries, sub-prefixes, next continuation token) from ListObjectsV2 XML."""
    root = ET.fromstring(xml_text)
    files = []
    for c in root.findall("s3:Contents", _NS):
        key = c.findtext("s3:Key", "", _NS)
        if key.endswith("/"):
            continue
        size = c.findtext("s3:Size", None, _NS)
        files.append(
            file_entry(
                key.rsplit("/", 1)[-1],
                BUCKET_URL + quote(key),
                int(size) if size is not None else None,
                key=key,
            )
        )
    prefixes = [p.text or "" for p in root.findall("s3:CommonPrefixes/s3:Prefix", _NS)]
    truncated = (root.findtext("s3:IsTruncated", "false", _NS) or "").lower() == "true"
    token = root.findtext("s3:NextContinuationToken", None, _NS) if truncated else None
    return files, prefixes, token


def list_prefix(prefix: str, client: httpx.Client) -> dict[str, Any]:
    files: list[dict[str, Any]] = []
    dirs: list[str] = []
    token = None
    while True:
        params = {"list-type": "2", "prefix": prefix, "delimiter": "/"}
        if token:
            params["continuation-token"] = token
        r = client.get(BUCKET_URL, params=params)
        r.raise_for_status()
        f, d, token = parse_listing(r.text)
        files.extend(f)
        dirs.extend(d)
        if not token:
            break
    notes = ["`directories` are sub-prefixes; list one with `abc:<prefix>`"] if dirs else []
    if not files and not dirs:
        notes.append(f"nothing under prefix {prefix!r}")
    return listing(
        f"abc:{prefix}",
        "abc",
        "dataset",
        BUCKET_URL + prefix,
        files,
        [],
        notes,
        dirs,
    )
