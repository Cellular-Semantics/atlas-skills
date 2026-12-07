"""GEO: supplementary files of a series, read from the NCBI HTTPS file tree."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import unquote

import httpx

from ..common import EXIT_BAD_INPUT, Blocker, file_entry, listing

GEO_FTP = "https://ftp.ncbi.nlm.nih.gov/geo/series"
MAX_HEAD = 25  # refine rounded index sizes with HEAD up to this many files

_ROW = re.compile(
    r'<a href="(?P<href>[^"]+)">[^<]*</a>\s+(?P<date>\d{4}-\d\d-\d\d \d\d:\d\d)\s+(?P<size>\S+)'
)
_UNITS = {"": 1, "K": 1024, "M": 1024**2, "G": 1024**3, "T": 1024**4}


def suppl_url(accession: str) -> str:
    n = accession[3:]
    return f"{GEO_FTP}/GSE{n[:-3]}nnn/{accession}/suppl/"


def landing_url(accession: str) -> str:
    return f"https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc={accession}"


def parse_size(text: str) -> int | None:
    """'849K' -> 869376. Index sizes are rounded, so this is approximate."""
    m = re.fullmatch(r"([\d.]+)([KMGT]?)", text.strip())
    if not m:
        return None
    return int(float(m.group(1)) * _UNITS[m.group(2)])


def parse_index(html: str, base_url: str) -> list[dict[str, Any]]:
    """Name, url and approximate size for each file in an Apache-style index page."""
    out = []
    for m in _ROW.finditer(html):
        href = m.group("href")
        if href.endswith("/") or href.startswith(("http:", "https:", "/", "?")):
            continue
        name = unquote(href)
        out.append(
            {"name": name, "url": base_url + href, "size_bytes": parse_size(m.group("size"))}
        )
    return out


def parse_filelist(text: str, tar_name: str, tar_url: str) -> list[dict[str, Any]]:
    """Members of one tar from GEO's filelist.txt (TSV: Archive/File, Name, Time, Size, Type).

    A `File` row belongs to the `Archive` row above it, so only the rows under
    `tar_name` are returned. A filelist with no `Archive` rows at all is taken to
    describe `tar_name` whole; the caller only passes one tar in that case.
    """
    members: list[dict[str, Any]] = []
    current: str | None = None
    seen_archive = False
    for line in text.splitlines():
        cols = line.split("\t")
        if len(cols) < 4 or line.startswith("#"):
            continue
        if cols[0] == "Archive":
            current, seen_archive = cols[1], True
            continue
        if cols[0] != "File" or (seen_archive and current != tar_name):
            continue
        size = int(cols[3]) if cols[3].isdigit() else None
        members.append(file_entry(cols[1], tar_url, size, archive=tar_name))
    return members


def _get(client: httpx.Client, url: str) -> httpx.Response:
    return client.get(url)


def list_geo(accession: str, client: httpx.Client) -> dict[str, Any]:
    base = suppl_url(accession)
    resp = _get(client, base)
    if resp.status_code == 404:
        raise Blocker(
            "not_found",
            f"No supplementary directory for {accession} (series missing or no supplementary files)",
            EXIT_BAD_INPUT,
            accession=accession,
        )
    resp.raise_for_status()
    notes: list[str] = []
    raw_entries = parse_index(resp.text, base)
    files: list[dict[str, Any]] = []
    approx = False
    for i, e in enumerate(raw_entries):
        if e["name"] == "filelist.txt":
            continue
        size = e["size_bytes"]
        if i < MAX_HEAD or len(raw_entries) <= MAX_HEAD:
            try:
                head = client.head(e["url"])
                cl = head.headers.get("content-length")
                if head.status_code < 400 and cl and cl.isdigit():
                    size = int(cl)
                else:
                    approx = approx or size is not None
            except httpx.HTTPError:
                approx = approx or size is not None
        else:
            approx = approx or size is not None
        files.append(file_entry(e["name"], e["url"], size))
    if approx:
        notes.append("some sizes come from the rounded index page and are approximate")
    tars = [f for f in files if f["format"] == "tar"]
    if tars and any(e["name"] == "filelist.txt" for e in raw_entries):
        fl = _get(client, base + "filelist.txt")
        if fl.status_code == 200:
            has_archive_rows = any(ln.startswith("Archive\t") for ln in fl.text.splitlines())
            for tar in tars:
                # Without Archive rows the members cannot be assigned to one of
                # several tars, so list them only when there is a single tar.
                if not has_archive_rows and len(tars) > 1:
                    notes.append("filelist.txt names no archive; tar members not listed")
                    break
                files.extend(parse_filelist(fl.text, tar["name"], tar["url"]))
            notes.append(
                "entries with an `archive` field are members of that tar, listed from "
                "filelist.txt; the tar has to be downloaded whole"
            )
        else:
            notes.append("a tar is present but filelist.txt could not be read")
    if not files:
        notes.append("the series has no supplementary files; data may be in a linked portal")
    return listing(accession, "geo", "dataset", landing_url(accession), files, [], notes)
