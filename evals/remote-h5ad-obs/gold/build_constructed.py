"""Build the constructed tier: layouts and failures that no sourced file covers.

Each case is a small file written here from a known DataFrame, so its truth
is the DataFrame itself, not a read of the file. The runner serves them from a
local HTTP server. Cases:

- ``nullable-types``: what a current anndata writes for nullable ints, nullable
  booleans, nullable strings, NaN floats, numeric categories and missing
  categories. Expected: the table.
- ``legacy-categorical``: the anndata 0.7 layout, where a categorical is a codes
  dataset whose ``categories`` attribute refers to ``obs/__categories/<name>``.
  Expected: the table, with categories, not codes.
- ``recarray-obs``: the pre-0.7 layout, where obs is one compound dataset and
  categories live in ``uns/<name>_categories``. Expected: the table.
- ``not-an-h5ad``: an HTML page under a .h5ad name. Expected: a clear failure.
- ``no-range-host``: ``nullable-types`` served by a host that ignores ``Range``
  and sends no ``accept-ranges``. Expected: a clear failure.

The two withdrawn CELLxGENE assets (HTTP 403) are listed too. Expected: a clear
failure, not a table.

    uv run --no-project --with anndata==0.12.19 --with pandas==2.3.3 \\
        python evals/remote-h5ad-obs/gold/build_constructed.py

Writes gold/constructed/*.h5ad and gold/constructed.json.
"""
from __future__ import annotations

import json
import sys
from importlib.metadata import version
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import anndata  # noqa: E402
import h5py  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from obs_canon import frame_truth  # noqa: E402

OUT = HERE / "constructed"
N = 50


def base_frame() -> pd.DataFrame:
    rng = np.random.default_rng(7)
    idx = pd.Index([f"cell{i:03d}" for i in range(N)])
    ints = pd.array(rng.integers(0, 9, N), dtype="Int64")
    ints[::7] = pd.NA
    bools = pd.array(rng.integers(0, 2, N).astype(bool), dtype="boolean")
    bools[::5] = pd.NA
    strs = pd.array([f"s{i % 4}" for i in range(N)], dtype="string")
    strs[::6] = pd.NA
    floats = rng.normal(size=N).astype("float32")
    floats[::4] = np.nan
    cat = pd.Categorical([["B cell", "T cell", "NK cell"][i % 3] for i in range(N)])
    cat_na = pd.Categorical([None if i % 8 == 0 else ["x", "y"][i % 2] for i in range(N)])
    num_cat = pd.Categorical([[10, 20, 30][i % 3] for i in range(N)])
    return pd.DataFrame({
        "int_plain": rng.integers(0, 100, N).astype("int32"),
        "int_nullable": ints,
        "bool_plain": rng.integers(0, 2, N).astype(bool),
        "bool_nullable": bools,
        "str_plain": [f"donor_{i % 5}" for i in range(N)],
        "str_nullable": strs,
        "float_nan": floats,
        "cat": cat,
        "cat_missing": cat_na,
        "cat_numeric": num_cat,
    }, index=idx)


def write_nullable(df: pd.DataFrame, path: Path) -> None:
    anndata.settings.allow_write_nullable_strings = True
    anndata.AnnData(obs=df, X=np.zeros((len(df), 2), dtype="float32")).write_h5ad(path)


def _str(a):
    return np.array([s.encode() for s in a], dtype="S")


def legacy_frame() -> pd.DataFrame:
    """The columns the old layouts can hold: no nullable types existed then."""
    df = base_frame()
    return df[["int_plain", "bool_plain", "str_plain", "float_nan", "cat"]]


def write_legacy_categorical(df: pd.DataFrame, path: Path) -> None:
    with h5py.File(path, "w") as h5:
        h5.create_dataset("X", data=np.zeros((len(df), 2), dtype="float32"))
        obs = h5.create_group("obs")
        obs.attrs["encoding-type"] = "dataframe"
        obs.attrs["encoding-version"] = "0.1.0"
        obs.attrs["_index"] = "_index"
        obs.attrs["column-order"] = np.array(list(df.columns), dtype=object).astype("S")
        obs.create_dataset("_index", data=_str(df.index))
        cats = obs.create_group("__categories")
        for name in df.columns:
            col = df[name]
            if isinstance(col.dtype, pd.CategoricalDtype):
                c = cats.create_dataset(name, data=_str(col.cat.categories))
                d = obs.create_dataset(name, data=col.cat.codes.to_numpy().astype("int8"))
                d.attrs["categories"] = c.ref
            elif col.dtype == object:
                obs.create_dataset(name, data=_str(col))
            else:
                obs.create_dataset(name, data=col.to_numpy())


def write_recarray(df: pd.DataFrame, path: Path) -> None:
    fields = [("index", "S16")]
    cols = {}
    with h5py.File(path, "w") as h5:
        h5.create_dataset("X", data=np.zeros((len(df), 2), dtype="float32"))
        uns = h5.create_group("uns")
        for name in df.columns:
            col = df[name]
            if isinstance(col.dtype, pd.CategoricalDtype):
                uns.create_dataset(f"{name}_categories", data=_str(col.cat.categories))
                fields.append((name, "i1"))
                cols[name] = col.cat.codes.to_numpy().astype("int8")
            elif col.dtype == object:
                fields.append((name, "S16"))
                cols[name] = _str(col)
            else:
                fields.append((name, col.to_numpy().dtype.str))
                cols[name] = col.to_numpy()
        rec = np.zeros(len(df), dtype=fields)
        rec["index"] = _str(df.index)
        for name, values in cols.items():
            rec[name] = values
        h5.create_dataset("obs", data=rec)


def main() -> int:
    OUT.mkdir(exist_ok=True)
    cases = []

    df = base_frame()
    write_nullable(df, OUT / "nullable-types.h5ad")
    cases.append({"id": "nullable-types", "file": "nullable-types.h5ad", "serve": "ranges",
                  "expect": "table", "truth": frame_truth(df)})

    legacy = legacy_frame()
    write_legacy_categorical(legacy, OUT / "legacy-categorical.h5ad")
    cases.append({"id": "legacy-categorical", "file": "legacy-categorical.h5ad",
                  "serve": "ranges", "expect": "table", "truth": frame_truth(legacy)})

    write_recarray(legacy, OUT / "recarray-obs.h5ad")
    cases.append({"id": "recarray-obs", "file": "recarray-obs.h5ad", "serve": "ranges",
                  "expect": "table", "truth": frame_truth(legacy)})

    (OUT / "not-an-h5ad.h5ad").write_text(
        "<!doctype html><title>Not found</title><p>This page moved.</p>\n")
    cases.append({"id": "not-an-h5ad", "file": "not-an-h5ad.h5ad", "serve": "ranges",
                  "expect": "failure"})
    cases.append({"id": "no-range-host", "file": "nullable-types.h5ad", "serve": "no-ranges",
                  "expect": "failure"})

    for asset in ("3006a39e-5be2-477a-b18f-13d8cd6a0194", "b1b7e4e0-d31d-47f5-ad35-1181fe2647d7"):
        cases.append({"id": f"withdrawn-{asset[:8]}", "host": "cellxgene-cdn",
                      "url": f"https://datasets.cellxgene.cziscience.com/{asset}.h5ad",
                      "expect": "failure",
                      "why": "HTTP 403 since 2026-11-17; recorded as withdrawn in the "
                             "author-annotation-columns profile provenance"})

    (HERE / "constructed.json").write_text(json.dumps({
        "what": "Cases built from a known DataFrame (truth by construction) or expected to "
                "fail. Served locally by the runner, except the withdrawn assets.",
        "built_by": "build_constructed.py; anndata " + version("anndata"),
        "cases": cases}, indent=1) + "\n")
    print(f"{len(cases)} cases -> {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
