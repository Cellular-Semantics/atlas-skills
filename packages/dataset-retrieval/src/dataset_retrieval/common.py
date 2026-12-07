"""Shared pieces: the blocker exception, HTTP client, file-entry helpers."""

from __future__ import annotations

import json
import math
import re
from typing import Any

import httpx

from . import __version__

USER_AGENT = f"dataset-retrieval/{__version__}"
TIMEOUT = 30.0

# Exit codes. 0 success; every non-zero code is accompanied by JSON with a `blocker`.
EXIT_BAD_INPUT = 2
EXIT_CONFIRM_SIZE = 3
EXIT_R = 4
EXIT_UNSUPPORTED = 5
EXIT_NETWORK = 6


class Blocker(Exception):
    """Something the caller (or a human) has to resolve before we can go on."""

    def __init__(self, code: str, message: str, exit_code: int = EXIT_BAD_INPUT, **extra: Any):
        super().__init__(message)
        self.code = code
        self.message = message
        self.exit_code = exit_code
        self.extra = extra

    def to_dict(self) -> dict[str, Any]:
        return {"blocker": self.code, "message": self.message, **self.extra}


def make_client(**kwargs: Any) -> httpx.Client:
    return httpx.Client(
        timeout=TIMEOUT,
        headers={"User-Agent": USER_AGENT},
        follow_redirects=True,
        **kwargs,
    )


def clean(obj: Any) -> Any:
    """Make numpy scalars, paths and NaN/inf JSON-safe."""
    import numpy as np

    if isinstance(obj, dict):
        return {str(k): clean(v) for k, v in obj.items()}
    if isinstance(obj, list | tuple):
        return [clean(v) for v in obj]
    if isinstance(obj, np.generic):
        obj = obj.item()
    if isinstance(obj, float) and not math.isfinite(obj):
        return None
    if isinstance(obj, bytes):
        return obj.decode("utf-8", "replace")
    if hasattr(obj, "__fspath__"):
        return str(obj)
    return obj


def dumps(obj: Any) -> str:
    return json.dumps(clean(obj), indent=2, sort_keys=False)


# --- file entries ------------------------------------------------------------------

_COMPRESSION = (".gz", ".bz2", ".zst")


def _strip_compression(lower: str) -> str:
    for ext in _COMPRESSION:
        if lower.endswith(ext):
            return lower[: -len(ext)]
    return lower


def _tokens(name: str) -> list[str]:
    return [t for t in re.split(r"[^a-z0-9]+", name.lower()) if t]


def infer_format(name: str) -> str:
    """Format from a file name; compression suffixes are ignored."""
    lower = _strip_compression(name.lower())
    toks = set(_tokens(lower))
    if lower.endswith(".h5ad"):
        return "h5ad"
    if lower.endswith(".h5"):
        if toks & {"filtered", "raw", "matrix", "10x"} or "feature_bc_matrix" in lower:
            return "10x_h5"
        return "hdf5"
    if lower.endswith((".hdf5", ".hdf")):
        return "hdf5"
    if lower.endswith(".mtx"):
        return "mtx"
    if lower.endswith((".tsv", ".txt", ".csv", ".tab")):
        if "barcodes" in toks or "barcode" in toks:
            return "barcodes"
        if toks & {"features", "genes"} and not (toks & {"counts", "tpm", "expression"}):
            return "features"
        if "readme" in toks:
            return "other"
        if lower.endswith(".csv"):
            return "csv"
        return "tsv" if lower.endswith(".tsv") else "txt_table"
    if lower.endswith(".loom"):
        return "loom"
    if lower.endswith((".rds", ".rdata", ".robj")):
        return "rds"
    if lower.endswith((".tar", ".tgz")):
        return "tar"
    if lower.endswith(".mat"):
        return "mat"
    if lower.endswith((".xlsx", ".xls")):
        return "xlsx"
    return "other"


_NORMALISED = {
    "tpm",
    "cpm",
    "fpkm",
    "rpkm",
    "normalized",
    "normalised",
    "norm",
    "log",
    "log1p",
    "log2",
    "lognorm",
    "logcounts",
}
_METADATA = {
    "metadata",
    "meta",
    "annotation",
    "annotations",
    "celltype",
    "celltypes",
    "cluster",
    "clusters",
    "clustering",
}
_COUNTS = {"counts", "count", "umi", "umis", "raw", "matrix"}
_RAW_READS = {"fastq", "fq", "bam", "sra", "cram"}
_SPATIAL = {"visium", "spatial", "spaceranger"}


def infer_role(name: str, fmt: str | None = None) -> str | None:
    """Heuristic role of a file. A hint for the caller, never a decision."""
    fmt = fmt or infer_format(name)
    lower = _strip_compression(name.lower())
    toks = set(_tokens(lower))
    raw_toks = set(re.split(r"[^A-Za-z0-9]+", name))
    if "readme" in toks:
        return "readme"
    if toks & _RAW_READS:
        return "raw_reads"
    if toks & _SPATIAL or "ST" in raw_toks or "tissue_positions" in lower:
        return "spatial"
    if fmt == "tar" or lower.endswith(".zip"):
        return "archive"
    if toks & _NORMALISED:
        return "normalised"
    if toks & _METADATA or "sample_info" in lower or "cell_type" in lower:
        return "metadata"
    if toks & _COUNTS or fmt == "mtx":
        return "counts"
    return None


def file_entry(name: str, url: str, size_bytes: int | None, **extra: Any) -> dict[str, Any]:
    fmt = infer_format(name)
    entry: dict[str, Any] = {
        "name": name,
        "url": url,
        "size_bytes": int(size_bytes) if size_bytes is not None else None,
        "format": fmt,
        "role_hint": infer_role(name, fmt),
    }
    entry.update(extra)
    return entry


def listing(
    accession: str,
    portal: str,
    kind: str = "dataset",
    landing_url: str | None = None,
    files: list[dict[str, Any]] | None = None,
    blockers: list[dict[str, Any]] | None = None,
    notes: list[str] | None = None,
    directories: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "accession": accession,
        "portal": portal,
        "kind": kind,
        "landing_url": landing_url,
        "files": files or [],
        "directories": directories or [],
        "blockers": blockers or [],
        "notes": notes or [],
    }


def filename_from_url(url: str) -> str:
    """The last path segment of `url`, decoded, reduced to a bare file name.

    Decoding happens before the split, so an encoded slash (`..%2F..%2Fx`) cannot
    smuggle a directory into the name; `.`, `..` and empty names become `download`.
    """
    from urllib.parse import unquote, urlparse

    decoded = unquote(urlparse(url).path).replace("\\", "/")
    name = decoded.rsplit("/", 1)[-1].strip()
    if name in ("", ".", "..") or "\x00" in name:
        return "download"
    return name
