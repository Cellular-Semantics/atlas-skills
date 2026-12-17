"""One canonical form for obs values, shared by the gold builder and the runner.

The gold is computed with `anndata` from a full download; the reader's output
comes from `h5ad-obs` over range requests, through parquet. The two sides use
different pandas versions and different dtypes for the same data (a nullable
integer is `Int64` in anndata and an object column in the reader; a categorical
may come back as categorical or as strings). So nothing is compared by dtype or
by pandas equality: each column is turned into a sequence of plain JSON values
and hashed.

Canonical value:
- missing (None, NaN, pd.NA, NaT) -> null
- bool / numpy bool -> true / false
- integer / numpy integer -> the integer
- float / numpy float -> the float (a float32 is widened exactly, so both
  sides agree as long as neither re-rounds it); an integral float stays a
  float, so 1.0 and 1 differ
- anything else -> str(value). Bytes are not decoded: anndata always gives
  str, so a reader that leaves HDF5 strings undecoded (b'x') must not match

A categorical column is hashed by its values, not its codes, so a reader that
keeps the codes and loses the categories fails the hash.

Needs only numpy and pandas, so it runs in both environments.
"""
from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Iterable

import numpy as np
import pandas as pd

#: Bump when the canonical form changes: gold hashed under one form cannot be
#: compared with output hashed under another.
CANON_VERSION = 1


def canon(v):
    if v is None or v is pd.NA or v is pd.NaT:
        return None
    if isinstance(v, (bool, np.bool_)):
        return bool(v)
    if isinstance(v, (int, np.integer)):
        return int(v)
    if isinstance(v, (float, np.floating)):
        f = float(v)
        return None if math.isnan(f) else f
    if isinstance(v, str):
        return v
    return str(v)


def kind(series: pd.Series) -> str:
    """A coarse kind that both sides can agree on whatever the dtype."""
    dt = series.dtype
    if isinstance(dt, pd.CategoricalDtype):
        return "categorical"
    if pd.api.types.is_bool_dtype(dt):
        return "bool"
    if pd.api.types.is_integer_dtype(dt):
        return "int"
    if pd.api.types.is_float_dtype(dt):
        return "float"
    vals = {type(canon(v)) for v in series.dropna().head(1000)}
    if vals <= {bool}:
        return "bool" if vals else "empty"
    if vals <= {int}:
        return "int"
    if vals <= {float, int}:
        return "float"
    return "string"


def digest(values: Iterable) -> str:
    h = hashlib.sha256()
    for v in values:
        h.update(json.dumps(canon(v), allow_nan=True, ensure_ascii=False).encode())
        h.update(b"\n")
    return h.hexdigest()


def column_truth(series: pd.Series) -> dict:
    values = series.astype(object) if isinstance(series.dtype, pd.CategoricalDtype) else series
    return {"kind": kind(series), "n_null": int(series.isna().sum()),
            "sha256": digest(values.tolist())}


def frame_truth(df: pd.DataFrame) -> dict:
    """The comparable truth of an obs table: shape, order, index and per-column hashes."""
    return {
        "canon_version": CANON_VERSION,
        "n_obs": len(df),
        "columns": [str(c) for c in df.columns],
        "index_sha256": digest(df.index.tolist()),
        "column_truth": {str(c): column_truth(df[c]) for c in df.columns},
    }
