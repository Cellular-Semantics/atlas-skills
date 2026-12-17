"""The range-read obs reader.

Works against any host that honours range requests (`accept-ranges: bytes`):
GCS, S3, Sanger COG, plain static hosts.
"""
from __future__ import annotations

import ssl
import time
import urllib.request
from dataclasses import dataclass

import certifi
import fsspec
import fsspec.implementations.http as fsh
import h5py
import numpy as np
import pandas as pd

CTX = ssl.create_default_context(cafile=certifi.where())


#: The name the obs index is written under, whatever the file called it. Part of
#: the dump's floor: every written table carries the cell ids under this name.
INDEX_NAME = "cell_id"


class ObsReadError(Exception):
    """The file could not be read, or is not shaped like an h5ad."""


@dataclass
class ReadStats:
    """How little was actually transferred -- the whole point of this route."""

    requests: int = 0
    bytes: int = 0
    seconds: float = 0.0
    total_bytes: int | None = None

    def as_dict(self) -> dict:
        return {"range_requests": self.requests, "bytes_fetched": self.bytes,
                "mb_fetched": round(self.bytes / 1e6, 1), "seconds": round(self.seconds, 1),
                "file_bytes": self.total_bytes}


# fsspec gives no per-file hook for byte accounting, so the HTTPFile class is
# swapped for a counting subclass. _ACTIVE is the stats object the current read
# is accumulating into; reads are serial, so one slot is enough.
_ACTIVE: list[ReadStats | None] = [None]


class _CountingHTTPFile(fsh.HTTPFile):
    def _fetch_range(self, start, end):
        stats = _ACTIVE[0]
        if stats is not None:
            stats.requests += 1
            stats.bytes += end - start
        return super()._fetch_range(start, end)


fsh.HTTPFile = _CountingHTTPFile


async def _get_client(**kwargs):
    # aiohttp does not read the macOS keychain, so an explicit certifi context is
    # required or GCS/S3 fail with CERTIFICATE_VERIFY_FAILED.
    # Nor does it read HTTP(S)_PROXY / NO_PROXY unless asked: without trust_env,
    # a read behind a proxy (a corporate network, a sandbox) fails on DNS.
    import aiohttp

    kwargs.setdefault("trust_env", True)
    return aiohttp.ClientSession(connector=aiohttp.TCPConnector(ssl=CTX), **kwargs)


def check_range_support(url: str) -> int | None:
    """Preflight: range reads are the whole point, so fail loudly without them."""
    req = urllib.request.Request(url, method="HEAD")
    try:
        with urllib.request.urlopen(req, context=CTX, timeout=30) as r:
            accept = (r.headers.get("accept-ranges") or "").lower()
            size = r.headers.get("content-length")
    except Exception as e:
        raise ObsReadError(f"Could not HEAD {url}: {e}") from e
    if accept != "bytes":
        raise ObsReadError(
            f"Host does not advertise range support (accept-ranges: {accept or 'absent'}). "
            "Reading obs remotely needs range requests; this file must be downloaded whole.")
    return int(size) if size else None


def decode(arr):
    """h5py gives bytes for HDF5 string types; decode to str."""
    if getattr(arr, "dtype", None) is not None and arr.dtype.kind in ("S", "O"):
        return np.array([x.decode() if isinstance(x, bytes) else x for x in arr])
    return arr


#: The group the anndata 0.7 layout keeps categorical values in. Not a column.
LEGACY_CATEGORIES = "__categories"

#: Field names the pre-0.7 record-array obs keeps the cell ids under.
RECARRAY_INDEX = ("index", "_index")


def legacy_categories(node) -> list | None:
    """The categories of an anndata 0.7 categorical, or None if `node` is not one.

    In that layout the column is a plain dataset of codes, and its
    ``categories`` attribute is an object reference to
    ``obs/__categories/<name>``. Read as a plain array it gives the codes, so
    a cell type becomes 0, 1, 2 (#135).
    """
    ref = node.attrs.get("categories")
    if isinstance(ref, h5py.Reference) and ref:
        return list(decode(node.file[ref][:]))
    return None


def open_h5(fileobj):
    """h5py.File, with a file that is not HDF5 reported as an ObsReadError."""
    try:
        return h5py.File(fileobj, "r")
    except OSError as e:
        raise ObsReadError(
            f"Could not open the file as HDF5, so it is not a readable h5ad ({e}). "
            "Check that the URL serves the file itself, not a page about it.") from e


def obs_node(h5):
    if "obs" not in h5:
        raise ObsReadError("No /obs group in this file -- is it really an h5ad?")
    return h5["obs"]


def is_recarray(obs) -> bool:
    """The pre-0.7 layout: obs is one compound dataset, not a group."""
    return isinstance(obs, h5py.Dataset)


def _recarray_categories(h5, name: str) -> list | None:
    uns = h5.get("uns")
    node = uns.get(f"{name}_categories") if isinstance(uns, h5py.Group) else None
    return list(decode(node[:])) if isinstance(node, h5py.Dataset) else None


def recarray_columns(obs) -> tuple[str | None, list[str]]:
    names = list(obs.dtype.names or ())
    if not names:
        raise ObsReadError("obs is a dataset with no fields: not an obs layout this "
                           "reader knows.")
    key = next((n for n in RECARRAY_INDEX if n in names), None)
    return key, [n for n in names if n != key]


def read_recarray(h5, columns: list[str] | None = None) -> pd.DataFrame:
    """Read a pre-0.7 record-array obs. Categoricals keep their codes in the
    record and their values in ``uns/<name>_categories``."""
    obs = h5["obs"]
    key, names = recarray_columns(obs)
    if columns:
        _check_known(columns, names)
        names = columns
    data = obs[:]  # one compound dataset: every field comes in the same read
    cols = {}
    for name in names:
        cats = _recarray_categories(h5, name)
        cols[name] = (pd.Categorical.from_codes(data[name], categories=cats)
                      if cats is not None else decode(data[name]))
    df = pd.DataFrame(cols)
    if key:
        df.index = pd.Index(decode(data[key]), name=INDEX_NAME)
    return df


def _check_known(columns: list[str], names: list[str]) -> None:
    unknown = [c for c in columns if c not in names]
    if unknown:
        raise ObsReadError(f"Unknown obs column(s): {', '.join(unknown)}. "
                           "Use --list-columns.")


def read_column(node):
    """Handle the AnnData obs column encodings. None means unrecognised."""
    if isinstance(node, h5py.Group):
        keys = set(node.keys())
        if {"categories", "codes"} <= keys:
            cats = list(decode(node["categories"][:]))
            return pd.Categorical.from_codes(node["codes"][:], categories=cats)
        if {"values", "mask"} <= keys:  # nullable integer / boolean
            values = node["values"][:].astype("object")
            values[node["mask"][:]] = None
            return values
        return None
    cats = legacy_categories(node)
    if cats is not None:
        return pd.Categorical.from_codes(node[:], categories=cats)
    return decode(node[:])


def index_key(obs) -> str | None:
    """The dataset holding obs's index, or None when there is none.

    AnnData names it in ``obs.attrs["_index"]``. That is ``"_index"`` by default,
    and in every CELLxGENE file seen, but a writer may use another name
    (``barcodes``, ``cell_id``); assuming ``_index`` would then read the cell ids
    as an ordinary column and drop the index.
    """
    key = obs.attrs.get("_index", "_index")
    if isinstance(key, bytes):
        key = key.decode()
    return key if key in obs else None


def column_order(obs) -> list[str]:
    skip = {index_key(obs), LEGACY_CATEGORIES}
    order = [c if isinstance(c, str) else c.decode()
             for c in obs.attrs.get("column-order", [])]
    names = [c for c in order if c not in skip] or [k for k in obs.keys() if k not in skip]
    for extra in obs.keys():  # column-order can lag the actual contents
        if extra not in skip and extra not in names:
            names.append(extra)
    return names


def _open(url: str, block_size_mb: float):
    fs = fsspec.filesystem("http", get_client=_get_client)
    # blockcache is essential: fsspec's default readahead cache keeps only the
    # current block, so h5py's scattered chunk reads refetch endlessly.
    return fs.open(url, block_size=int(block_size_mb * 1024 * 1024),
                   cache_type="blockcache", cache_options={"maxblocks": 4096})


def _kind(node) -> str:
    if isinstance(node, h5py.Group) or legacy_categories(node) is not None:
        return "categorical"
    return str(node.dtype)


def list_columns(url: str, *, block_size_mb: float = 2.0,
                 opener=None) -> tuple[list[dict], ReadStats]:
    """The obs columns and their storage kind. Still reads HDF5 metadata, which is
    most of the cost of a full obs read."""
    stats = ReadStats()
    _ACTIVE[0] = stats
    t0 = time.time()
    try:
        with open_h5((opener or _open)(url, block_size_mb)) as h5:
            obs = obs_node(h5)
            if is_recarray(obs):
                _, names = recarray_columns(obs)
                out = [{"name": n,
                        "kind": "categorical" if _recarray_categories(h5, n) is not None
                        else str(obs.dtype[n])} for n in names]
            else:
                out = [{"name": n, "kind": _kind(obs[n])} for n in column_order(obs)]
    finally:
        stats.seconds = time.time() - t0
        _ACTIVE[0] = None
    return out, stats


def read_obs(url: str, *, columns: list[str] | None = None, block_size_mb: float = 2.0,
             opener=None) -> tuple[pd.DataFrame, list[str], ReadStats]:
    """Read obs (or just `columns`) into a DataFrame.

    Returns (df, skipped_column_names, stats).

    `opener` is an injection point for tests: a callable (url, block_size_mb) ->
    file-like. Production always uses the fsspec HTTP path.
    """
    stats = ReadStats()
    _ACTIVE[0] = stats
    t0 = time.time()
    try:
        with open_h5((opener or _open)(url, block_size_mb)) as h5:
            obs = obs_node(h5)
            if is_recarray(obs):
                return read_recarray(h5, columns), [], stats
            names = column_order(obs)
            if columns:
                _check_known(columns, names)
                names = columns
            key = index_key(obs)
            index = decode(obs[key][:]) if key else None
            cols, skipped = {}, []
            for name in names:
                value = read_column(obs[name])
                if value is None:
                    skipped.append(name)
                else:
                    cols[name] = value
    finally:
        stats.seconds = time.time() - t0
        _ACTIVE[0] = None

    df = pd.DataFrame(cols)
    if index is not None:
        df.index = pd.Index(index, name=INDEX_NAME)
    return df, skipped, stats
