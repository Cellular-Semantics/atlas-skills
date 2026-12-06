#!/usr/bin/env python3
"""Our territory and neighbour scores against the R reference implementations, on one section.

    R_LIBS_USER=<lib with adehabitatHR, spatstat, jsonlite> \
      packages/cell-positions/.venv/bin/python evals/cell-positions/r_reference.py [--dataset yao2023-wmb-merfish]

On the section with most cells, for every pair among its 12 most numerous
supertypes:

- territory: our grid Bhattacharyya coefficient and 90% containment, computed
  in 2D on the section's native coordinates at 100 µm, against
  ``adehabitatHR::kerneloverlap`` BA and PHR (kernel UDs, href bandwidth,
  90% home ranges). The methods differ by design (histogram versus kernel),
  so agreement is judged by rank (Spearman), not value;
- neighbours: our share of a cells with a b cell within 30 µm, from the same
  code path Layer 2 uses, against ``spatstat`` ``Gcross`` at r = 30 µm with no
  edge correction, which is the same quantity and must agree exactly.

Writes r_reference.json beside this script. Not in CI: needs R and the data.
"""

from __future__ import annotations

import argparse
import itertools
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import sparse
from scipy.stats import spearmanr

from cell_positions import dataset
from cell_positions.colocation import bhattacharyya
from cell_positions.neighbours import _section_counts
from cell_positions.profile import Profile
from cell_positions.territory import territory

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def grid_scores(xy: np.ndarray, labels: np.ndarray, a: str, b: str, voxel: float = 100.0):
    idx = np.floor((xy - xy.min(axis=0)) / voxel).astype(np.int64)
    flat = idx[:, 0] * (idx[:, 1].max() + 1) + idx[:, 1]
    cols, col = np.unique(flat, return_inverse=True)

    def row(t):
        m = labels == t
        r = sparse.csr_matrix((np.ones(int(m.sum())), (np.zeros(int(m.sum()), dtype=int), col[m])), shape=(1, len(cols)))
        r.sum_duplicates()
        return r
    ra, rb = row(a), row(b)
    p = sparse.vstack([ra, rb]).tocsr()
    bc = float(bhattacharyya(sparse.diags(1.0 / np.asarray(p.sum(axis=1)).ravel()) @ p)[0, 1])
    ta, tb = territory(ra, 0.9), territory(rb, 0.9)
    ca = ra.toarray().ravel()[tb].sum() / ra.data.sum()
    cb = rb.toarray().ravel()[ta].sum() / rb.data.sum()
    return bc, float(ca), float(cb)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", default="yao2023-wmb-merfish")
    ap.add_argument("--n-types", type=int, default=12)
    a = ap.parse_args()
    root = ROOT / "datasets" / "data"
    ds = dataset.load(root / "converted" / f"{a.dataset}.h5ad", root, "supertype")
    sec = pd.Series(ds.section).value_counts().index[0]
    m = ds.section == sec
    xy, labels = ds.native_um[m], ds.types[m].astype(str)
    top = pd.Series(labels).value_counts().head(a.n_types).index.tolist()
    pairs = list(itertools.combinations(top, 2))
    prof = Profile(dataset_id=ds.dataset_id, data_sha256=ds.data_sha256, level="supertype")

    names, codes = np.unique(labels, return_inverse=True)
    pos = {n: i for i, n in enumerate(names)}
    a_codes = [pos[x] for x, _ in pairs]
    b_codes = [pos[y] for _, y in pairs]
    ours_nb = _section_counts(xy, codes, a_codes, b_codes, prof, observed=True)

    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        pd.DataFrame({"x": xy[:, 0], "y": xy[:, 1], "label": labels}).to_csv(t / "cells.csv", index=False)
        pd.DataFrame(pairs, columns=["a", "b"]).to_csv(t / "pairs.csv", index=False)
        p = subprocess.run(["Rscript", str(HERE / "r_reference.R"), str(t / "cells.csv"), str(t / "pairs.csv"),
                            str(t / "out.json")], capture_output=True, text=True)
        if p.returncode != 0:
            sys.exit(f"Rscript failed:\n{p.stderr[-3000:]}")
        ref = json.loads((t / "out.json").read_text())

    rows = []
    for (x, y), r in zip(pairs, ref, strict=True):
        bc, ca, cb = grid_scores(xy, labels, x, y)
        _edges, n_a, within, _local = ours_nb[(pos[x], pos[y])]
        rows.append({"a": ds.name(x), "b": ds.name(y), "bc": round(bc, 4), "contain_a_in_b": round(ca, 4),
                     "contain_b_in_a": round(cb, 4), "r_ba": r["ba"], "r_phr_a_in_b": r["phr_a_in_b"],
                     "r_phr_b_in_a": r["phr_b_in_a"], "frac_within_30": round(within / n_a, 6),
                     "r_gcross_30": r["gcross_30"]})
    df = pd.DataFrame(rows)
    rho_ba = spearmanr(df["bc"], df["r_ba"]).statistic
    rho_phr = spearmanr(np.r_[df["contain_a_in_b"], df["contain_b_in_a"]],
                        np.r_[df["r_phr_a_in_b"], df["r_phr_b_in_a"]]).statistic
    g_diff = float((df["frac_within_30"] - df["r_gcross_30"]).abs().max())
    result = {"dataset": a.dataset, "section": sec, "n_cells_section": int(m.sum()), "n_pairs": len(df),
              "spearman_bc_vs_adehabitat_ba": round(float(rho_ba), 3),
              "spearman_containment_vs_adehabitat_phr": round(float(rho_phr), 3),
              "max_abs_diff_frac_within_30_vs_gcross": g_diff,
              "rows": rows}
    (HERE / "r_reference.json").write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n")
    print(json.dumps({k: v for k, v in result.items() if k != "rows"}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
