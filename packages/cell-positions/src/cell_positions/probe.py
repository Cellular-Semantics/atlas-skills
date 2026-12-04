"""Evidence for a conversion spec, from a sample of the source file.

``profile`` says what each column looks like: numeric range, whether it is
constant within a section (a section position, not an in-plane coordinate),
and what unit its range suggests. ``probe_coords`` settles CCF axis order and
units: it places a sample of cells in the annotation volume under every
permutation of the three columns and both units, and scores each by how often
the cell lands in a painted voxel and, when the source has its own
parcellation index, how often the two agree. A correct reading agrees ~94% at
25 µm; a swapped AP/ML ~5%. Column names are not evidence.

Verdicts: ``clear`` (agreement ≥ 0.90 and ≥ 0.20 ahead of the next reading),
``plausible`` (the painted-only equivalent; never enough on its own),
``ambiguous``, and ``no_fit`` (no reading scores 0.5: not CCF coordinates).
"""

from __future__ import annotations

import itertools

import numpy as np
import pandas as pd

from cell_positions.ccf import AXES, AnnotationVolume

UNIT_FACTOR = {"mm": 1000.0, "um": 1.0}

#: Best agreement at or above this, with a clear margin, is "clear".
CLEAR_AGREEMENT = 0.90
CLEAR_MARGIN = 0.20
#: Painted fraction only (no source parcellation): weaker evidence, so a higher bar.
CLEAR_PAINTED = 0.95
#: Best score under this: no reading fits, so the columns are not CCF at all.
NO_FIT = 0.50


def _unit_hint(lo: float, hi: float) -> str | None:
    span = hi - lo
    if not np.isfinite(span) or span <= 0:
        return None
    # A mouse brain is ~13 x 8 x 11 mm. Spans of a few to ~15 read as mm;
    # thousands as µm. Anything else gets no hint.
    if 1 <= span <= 20 and lo >= -1 and hi <= 20:
        return "range fits mm in a mouse brain"
    if 1000 <= span <= 20000 and lo >= -1000 and hi <= 20000:
        return "range fits um in a mouse brain"
    return None


def profile(df: pd.DataFrame, section_column: str | None = None) -> list[dict]:
    rows = []
    for col in df.columns:
        s = df[col]
        num = pd.to_numeric(s, errors="coerce")
        numeric = num.notna().sum() >= 0.9 * s.notna().sum() and s.notna().any()
        row = {"column": col, "n_missing": int(s.isna().sum()), "n_unique": int(s.nunique()),
               "numeric": bool(numeric),
               "examples": [str(v) for v in s.dropna().unique()[:3]]}
        if numeric:
            lo, hi = float(num.min()), float(num.max())
            integral = bool((num.dropna() == num.dropna().round()).all())
            # Integer columns are indices and aliases far more often than coordinates.
            row.update({"min": lo, "max": hi, "integer": integral,
                        "unit_hint": None if integral else _unit_hint(lo, hi)})
            if section_column and section_column in df.columns and col != section_column:
                per = num.groupby(df[section_column]).nunique()
                multi = per[df.groupby(section_column).size().reindex(per.index) > 1]
                if len(multi):
                    row["constant_within_section"] = round(float((multi <= 1).mean()), 4)
        rows.append(row)
    return rows


def probe_coords(df: pd.DataFrame, columns: list[str], volume: AnnotationVolume,
                 parcellation_column: str | None = None) -> dict:
    """Score every (permutation, unit) reading of three columns as CCF (AP, DV, ML)."""
    raw = df[columns].apply(pd.to_numeric, errors="coerce").to_numpy(dtype=float)
    keep = np.all(np.isfinite(raw), axis=1)
    raw = raw[keep]
    parc = None
    if parcellation_column:
        parc = pd.to_numeric(df.loc[keep, parcellation_column], errors="coerce").to_numpy()
    candidates = []
    for perm in itertools.permutations(range(3)):
        for unit, factor in UNIT_FACTOR.items():
            labels = volume.lookup(raw[:, perm] * factor)
            row = {
                "columns_as_ap_dv_ml": [columns[i] for i in perm],
                "unit": unit,
                "in_bounds": round(float(np.mean(labels >= 0)), 4),
                "painted": round(float(np.mean(labels > 0)), 4),
            }
            if parc is not None:
                row["agreement"] = round(float(np.mean(labels == parc)), 4)
            candidates.append(row)
    key = "agreement" if parc is not None else "painted"
    candidates.sort(key=lambda r: (r[key], r["painted"]), reverse=True)
    best, second = candidates[0], candidates[1]
    bar = CLEAR_AGREEMENT if parc is not None else CLEAR_PAINTED
    if best[key] >= bar and best[key] - second[key] >= CLEAR_MARGIN:
        # Painted-only can never be clear: Zhuang's *section* x, y, z read as
        # (z, y, x) put 96% of cells in painted voxels without being CCF.
        verdict = "clear" if parc is not None else "plausible"
    elif best[key] < NO_FIT:
        # No reading puts these cells where the atlas says they are: these are
        # not CCF coordinates (section or reconstructed space, or another atlas).
        verdict = "no_fit"
    else:
        verdict = "ambiguous"
    if parc is None:
        why = ("scored by the fraction landing in painted voxels only. That cannot tell CCF from "
               "section coordinates of a roughly aligned brain, so it is never 'clear': confirm "
               "with a parcellation index column, the source's documentation, or the user")
    else:
        why = "scored by agreement with the source's own parcellation index"
    return {
        "axes": list(AXES),
        "n_cells": int(keep.sum()),
        "n_dropped_nonfinite": int((~keep).sum()),
        "score": key,
        "verdict": verdict,
        "basis": why,
        "best": best,
        "runner_up": second,
        "candidates": candidates,
        "volume": {"path": volume.path, "resolution_um": volume.resolution_um,
                   "shape": list(volume.shape)},
    }
