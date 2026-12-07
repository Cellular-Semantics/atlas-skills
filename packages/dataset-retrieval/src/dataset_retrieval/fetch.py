"""Streamed download with sha256, a size gate, and a cache check."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import httpx

from .common import (
    EXIT_BAD_INPUT,
    EXIT_CONFIRM_SIZE,
    EXIT_NETWORK,
    Blocker,
    filename_from_url,
    make_client,
)

DEFAULT_MAX_BYTES = 2 * 1024**3
CHUNK = 1024 * 1024


def filename_for(url: str) -> str:
    return filename_from_url(url)


def _sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(CHUNK), b""):
            h.update(chunk)
    return h.hexdigest()


def head_size(url: str, client: httpx.Client) -> int | None:
    r = client.head(url)
    if r.status_code >= 400:
        raise Blocker(
            "network_error",
            f"HEAD {url} answered {r.status_code}",
            EXIT_NETWORK,
            url=url,
            status=r.status_code,
        )
    cl = r.headers.get("content-length")
    return int(cl) if cl and cl.isdigit() else None


def fetch(
    url: str,
    out_dir: Path | str,
    yes: bool = False,
    max_bytes: int = DEFAULT_MAX_BYTES,
    client: httpx.Client | None = None,
) -> dict[str, Any]:
    own = client is None
    client = client or make_client()
    try:
        size = head_size(url, client)
        if not yes and (size is None or size > max_bytes):
            raise Blocker(
                "confirm_size",
                "size is unknown"
                if size is None
                else f"{size} bytes exceeds --max-bytes {max_bytes}",
                EXIT_CONFIRM_SIZE,
                url=url,
                size_bytes=size,
                max_bytes=max_bytes,
            )
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        dest = (out / filename_for(url)).resolve()
        if dest.parent != out.resolve():
            raise Blocker(
                "unsafe_filename",
                f"{url} would be written outside {out}",
                EXIT_BAD_INPUT,
                url=url,
            )
        if size is not None and dest.exists() and dest.stat().st_size == size:
            return {
                "url": url,
                "path": str(dest),
                "size_bytes": size,
                "sha256": _sha256_of(dest),
                "cached": True,
            }
        part = dest.with_name(dest.name + ".part")
        h = hashlib.sha256()
        n = 0
        with client.stream("GET", url) as r:
            if r.status_code >= 400:
                raise Blocker(
                    "network_error",
                    f"GET {url} answered {r.status_code}",
                    EXIT_NETWORK,
                    url=url,
                    status=r.status_code,
                )
            with open(part, "wb") as fh:
                for chunk in r.iter_raw(CHUNK):
                    fh.write(chunk)
                    h.update(chunk)
                    n += len(chunk)
        if size is not None and n != size:
            part.unlink(missing_ok=True)
            raise Blocker(
                "network_error",
                f"short read: got {n} of {size} bytes",
                EXIT_NETWORK,
                url=url,
            )
        part.replace(dest)
        return {
            "url": url,
            "path": str(dest),
            "size_bytes": n,
            "sha256": h.hexdigest(),
            "cached": False,
        }
    except httpx.HTTPError as exc:
        raise Blocker(
            "network_error", f"{exc.__class__.__name__}: {exc}", EXIT_NETWORK, url=url
        ) from exc
    finally:
        if own:
            client.close()
