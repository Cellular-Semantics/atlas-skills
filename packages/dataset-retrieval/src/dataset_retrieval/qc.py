"""Quality checks on an h5ad: what is in X and raw.X, and what the genes look like.

Judgement-free: it says whether a matrix looks like counts, normalised or scaled values,
what kind of gene ids are in var, and which species they suggest. Which obs column is the
label is somebody else's question, so obs is reported as column names only.
"""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path
from typing import Any

import anndata as ad
import h5py
import numpy as np
import pandas as pd
import scipy.sparse as sp

from .common import EXIT_BAD_INPUT, Blocker

SAMPLE_ROWS = 1000
SAMPLE_GENES = 500

_ENSEMBL = re.compile(r"^ENS([A-Z]{0,6}?)[GTP]\d{6,}(\.\d+)?$")
_ENTREZ = re.compile(r"^\d+$")
_SYMBOL = re.compile(r"^[A-Za-z][A-Za-z0-9\-._@]*$")

# Ensembl species infixes: ENSG... is human, ENSMUSG... is mouse, and so on.
ENSEMBL_SPECIES = {
    "": "human",
    "MUS": "mouse",
    "MMU": "macaque",
    "RNO": "rat",
    "DAR": "zebrafish",
    "MFA": "cynomolgus_macaque",
    "CJA": "marmoset",
    "SSC": "pig",
    "GGO": "gorilla",
    "PTR": "chimpanzee",
    "PAN": "bonobo",
    "CAF": "dog",
    "BTA": "cow",
    "GAL": "chicken",
    "OCU": "rabbit",
    "XET": "xenopus_tropicalis",
    "MOD": "opossum",
    "ECA": "horse",
    "OAR": "sheep",
}


# --- matrix ------------------------------------------------------------------------------


def sample_rows(n_rows: int, limit: int = SAMPLE_ROWS) -> np.ndarray:
    """Evenly spaced row indices, at most `limit`, sorted."""
    if n_rows <= limit:
        return np.arange(n_rows)
    return np.unique(np.linspace(0, n_rows - 1, limit).astype(int))


def analyse_sample(sample: Any, shape: tuple[int, int] | None = None) -> dict[str, Any]:
    """Statistics of a (sampled) row block: dense array or scipy sparse."""
    is_sparse = sp.issparse(sample)
    dtype = str(sample.dtype)
    if is_sparse:
        data = sample.data
        has_zeros_implicit = sample.nnz < sample.shape[0] * sample.shape[1]
        row_sums = np.asarray(sample.sum(axis=1)).ravel().astype(np.float64)
    else:
        arr = np.asarray(sample)
        data = arr.ravel()
        has_zeros_implicit = False
        row_sums = arr.sum(axis=1, dtype=np.float64) if arr.ndim == 2 else np.array([])
    if data.size:
        dmin, dmax = float(np.min(data)), float(np.max(data))
        finite = np.isfinite(data)
        all_int = bool(np.allclose(data[finite], np.round(data[finite])))
        has_nan = bool((~finite).any())
    else:
        dmin = dmax = 0.0
        all_int, has_nan = True, False
    if has_zeros_implicit:
        dmin, dmax = min(dmin, 0.0), max(dmax, 0.0)
    nonneg = dmin >= 0
    if row_sums.size:
        med = float(np.median(row_sums))
        q1, q3 = (float(v) for v in np.percentile(row_sums, [25, 75]))
        mean = float(row_sums.mean())
        cv = float(row_sums.std() / mean) if mean > 0 else None
    else:
        med = q1 = q3 = 0.0
        cv = None
    stats: dict[str, Any] = {
        "shape": list(shape) if shape else list(sample.shape),
        "dtype": dtype,
        "sparse": bool(is_sparse),
        "sampled_rows": int(sample.shape[0]),
        "all_integer": all_int,
        "non_negative": bool(nonneg),
        "has_nan": has_nan,
        "min": dmin,
        "max": dmax,
        "row_sum_median": med,
        "row_sum_iqr": [q1, q3],
        "row_sum_cv": cv,
    }
    stats["kind"] = classify(stats)
    return stats


def classify(s: dict[str, Any]) -> str:
    """counts | normalised_total | log_normalised | scaled | unknown, from the stats."""
    if s["max"] == 0 and s["min"] == 0:
        return "unknown"
    if not s["non_negative"]:
        return "scaled"
    cv = s["row_sum_cv"]
    constant_sums = cv is not None and cv < 0.02 and s["row_sum_median"] >= 100
    if s["all_integer"]:
        # integer values with identical row sums are rounded CPM, not sequencing depth
        if cv is not None and cv < 0.001 and s["row_sum_median"] >= 1000:
            return "normalised_total"
        return "counts"
    if constant_sums:
        return "normalised_total"
    if s["max"] < 20:
        return "log_normalised"
    return "unknown"


def matrix_report_from_array(X: Any) -> dict[str, Any]:
    """Convenience for in-memory matrices (tests, callers holding an AnnData)."""
    idx = sample_rows(X.shape[0])
    block = X[idx]
    if sp.issparse(block):
        block = block.tocsr()
    return analyse_sample(block, tuple(X.shape))


def _read_x_rows(group: h5py.Group | h5py.Dataset, limit: int = SAMPLE_ROWS):
    """Sample rows of an h5ad matrix element without reading the whole thing."""
    if isinstance(group, h5py.Dataset):
        n = group.shape[0]
        idx = sample_rows(n, limit)
        return group[idx, :] if len(idx) < n else group[:], tuple(group.shape)
    enc = group.attrs.get("encoding-type", group.attrs.get("h5sparse_format", ""))
    if isinstance(enc, bytes):
        enc = enc.decode()
    shape = tuple(int(v) for v in group.attrs.get("shape", group.attrs.get("h5sparse_shape")))
    if str(enc).startswith("csr"):
        idx = sample_rows(shape[0], limit)
        sd = ad.io.sparse_dataset(group)
        return sd[idx], shape
    # csc and unknown encodings: read it all (row access on CSC is a full scan anyway)
    X = ad.io.read_elem(group)
    idx = sample_rows(shape[0], limit)
    return X[idx], shape


# --- genes ---------------------------------------------------------------------------------


def _evenly(values: list[str], limit: int) -> list[str]:
    if len(values) <= limit:
        return values
    return [values[i] for i in np.linspace(0, len(values) - 1, limit).astype(int)]


def classify_gene_ids(names: list[str], limit: int = SAMPLE_GENES) -> dict[str, Any]:
    """gene_id_type, species_guess and basis for a list of var_names."""
    sample = _evenly([str(n) for n in names], limit)
    n = len(sample)
    if n == 0:
        return {"gene_id_type": "unknown", "species_guess": None, "basis": "no genes"}
    kinds = Counter()
    species = Counter()
    for g in sample:
        m = _ENSEMBL.match(g)
        if m:
            kinds["ensembl"] += 1
            species[ENSEMBL_SPECIES.get(m.group(1), f"ensembl_{m.group(1) or 'ENS'}")] += 1
        elif _ENTREZ.match(g):
            kinds["entrez"] += 1
        elif _SYMBOL.match(g):
            kinds["symbol"] += 1
        else:
            kinds["other"] += 1
    top, top_n = kinds.most_common(1)[0]
    if top_n / n >= 0.9 and top != "other":
        gtype = top
    elif top_n / n >= 0.9:
        gtype = "unknown"
    elif sum(1 for k, v in kinds.items() if k != "other" and v / n >= 0.1) >= 2:
        gtype = "mixed"
    else:
        gtype = top if top != "other" else "unknown"
    out: dict[str, Any] = {"gene_id_type": gtype, "species_guess": None, "basis": None}
    if species:
        sp_top, sp_n = species.most_common(1)[0]
        out["species_guess"] = sp_top
        out["basis"] = f"ensembl_prefix: {sp_n}/{kinds['ensembl']} sampled ids are {sp_top}"
        if len(species) > 1:
            out["basis"] += f" (also {dict(species)})"
        return out
    symbols = [g for g in sample if _SYMBOL.match(g) and sum(c.isalpha() for c in g) >= 2]
    if gtype in ("symbol", "mixed") and symbols:
        up = sum(g == g.upper() for g in symbols) / len(symbols)
        cap = sum(g[0].isupper() and any(c.islower() for c in g) for g in symbols) / len(
            symbols
        )
        low = sum(g == g.lower() for g in symbols) / len(symbols)
        if up >= 0.7:
            out["species_guess"] = "human_or_primate"
            out["basis"] = (
                f"symbol_case: {up:.0%} of {len(symbols)} sampled symbols are ALLCAPS"
            )
        elif cap >= 0.7:
            out["species_guess"] = "mouse_or_rat"
            out["basis"] = (
                f"symbol_case: {cap:.0%} of {len(symbols)} sampled symbols are Capitalised"
            )
        elif low >= 0.7:
            out["species_guess"] = "zebrafish_like"
            out["basis"] = (
                f"symbol_case: {low:.0%} of {len(symbols)} sampled symbols are lowercase"
            )
        else:
            out["basis"] = (
                f"symbol_case: mixed (ALLCAPS {up:.0%}, Capitalised {cap:.0%}, lowercase {low:.0%})"
            )
    else:
        out["basis"] = "no Ensembl ids or symbols to judge from"
    return out


def var_report(var: pd.DataFrame) -> dict[str, Any]:
    names = [str(v) for v in var.index]
    rep = classify_gene_ids(names)
    rep["n_genes"] = len(names)
    rep["duplicate_var_names"] = int(pd.Index(names).duplicated().sum())
    rep["columns"] = [str(c) for c in var.columns]
    return rep


# --- whole file ----------------------------------------------------------------------------


def qc_h5ad(path: Path | str) -> dict[str, Any]:
    p = Path(path)
    if not p.exists():
        raise Blocker("unreadable_input", f"{p} does not exist", EXIT_BAD_INPUT, path=str(p))
    try:
        f = h5py.File(p, "r")
    except OSError as exc:
        raise Blocker(
            "unreadable_input", f"{p} is not a readable HDF5/h5ad file: {exc}", EXIT_BAD_INPUT
        ) from exc
    warnings: list[str] = []
    with f:
        if "obs" not in f or "var" not in f:
            raise Blocker(
                "unreadable_input", f"{p.name} has no obs/var; not an h5ad", EXIT_BAD_INPUT
            )
        obs = ad.io.read_elem(f["obs"])
        var = ad.io.read_elem(f["var"])
        x_rep = raw_rep = raw_var_rep = None
        if "X" in f:
            block, shape = _read_x_rows(f["X"])
            x_rep = analyse_sample(block.tocsr() if sp.issparse(block) else block, shape)
        else:
            warnings.append("no X in the file")
        has_raw = "raw" in f and "X" in f["raw"]
        if has_raw:
            block, shape = _read_x_rows(f["raw"]["X"])
            raw_rep = analyse_sample(block.tocsr() if sp.issparse(block) else block, shape)
            if "var" in f["raw"]:
                raw_var_rep = var_report(ad.io.read_elem(f["raw"]["var"]))
    n_cells, n_genes = len(obs), len(var)
    usable = None
    if x_rep and x_rep["kind"] == "counts":
        usable = "X"
    elif raw_rep and raw_rep["kind"] == "counts":
        usable = "raw.X"
        if x_rep and x_rep["kind"] != "counts":
            warnings.append(f"X is {x_rep['kind']}; the counts are in raw.X")
    if usable is None:
        kinds = [r["kind"] for r in (x_rep, raw_rep) if r]
        warnings.append(
            f"no matrix looks like raw counts (found: {', '.join(kinds) or 'nothing'})"
        )
    if x_rep and x_rep["has_nan"]:
        warnings.append("X contains NaN or inf")
    vrep = var_report(var)
    if vrep["duplicate_var_names"]:
        warnings.append(f"{vrep['duplicate_var_names']} duplicate var_names")
    if vrep["gene_id_type"] in ("mixed", "unknown"):
        warnings.append(f"gene ids are {vrep['gene_id_type']}; check var before mapping")
    if raw_rep and raw_rep["shape"][1] != n_genes and usable == "raw.X":
        warnings.append("raw.X has a different gene set from X; use raw.var for its gene names")
    return {
        "path": str(p),
        "n_cells": n_cells,
        "n_genes": n_genes,
        "X": x_rep,
        "raw_X": raw_rep,
        "var": vrep,
        "raw_var": raw_var_rep,
        "obs_columns": [str(c) for c in obs.columns],
        "usable_counts": usable,
        "warnings": warnings,
    }
