#!/usr/bin/env python3
"""Layer 2 against squidpy's neighbourhood enrichment, at subclass level, on one dataset.

    packages/cell-positions/.venv-interop/bin/python evals/cell-positions/squidpy_crosscheck.py [--dataset zhuang-abca-4]

squidpy ``gr.nhood_enrichment`` scores every pair of types on a kNN graph built
per section (``library_key="section_id"``) against a *global* label
permutation, symmetrically. Layer 2 scores a→b against a *local* baseline
(cells shifted ≤ 100 µm). They answer different questions, so this is a
sanity check, not a reproduction: pairs squidpy finds strongly enriched should
mostly score CLQ > 1 here, and the rank correlation should be clearly
positive. Pairs where they disagree are the ones where the local baseline
matters: types sharing a region look enriched against a global shuffle.

Writes squidpy_crosscheck.json beside this script. Needs the [interop] extra.
"""

from __future__ import annotations

import argparse
import contextlib
import itertools
import json
import sys
from pathlib import Path

import anndata as ad
import numpy as np
import pandas as pd
from scipy.stats import spearmanr

from cell_positions import dataset
from cell_positions.neighbours import score_pairs
from cell_positions.profile import Profile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", default="zhuang-abca-4")
    ap.add_argument("--level", default="subclass")
    ap.add_argument("--n-types", type=int, default=15)
    a = ap.parse_args()
    import squidpy as sq

    root = ROOT / "datasets" / "data"
    h5ad = root / "converted" / f"{a.dataset}.h5ad"
    ds = dataset.load(h5ad, root, a.level)
    top = pd.Series(ds.types.astype(str)).value_counts().head(a.n_types).index.tolist()

    adata = ad.read_h5ad(h5ad)
    adata.obs["t"] = pd.Categorical(ds.types.astype(str))
    adata = adata[adata.obs["t"].isin(top)].copy()
    adata.obs["t"] = adata.obs["t"].cat.remove_unused_categories()
    with contextlib.redirect_stdout(sys.stderr):
        sq.gr.spatial_neighbors(adata, library_key="section_id", coord_type="generic", n_neighs=10)
        sq.gr.nhood_enrichment(adata, cluster_key="t", n_perms=200, seed=0, show_progress_bar=False)
    z = adata.uns["t_nhood_enrichment"]["zscore"]
    cats = list(adata.obs["t"].cat.categories)

    pairs = list(itertools.combinations(top, 2))
    prof = Profile(dataset_id=ds.dataset_id, data_sha256=ds.data_sha256, level=a.level).with_overrides(n_shifts=10)
    ours = {(r["type_a"], r["type_b"]): r for r in score_pairs(ds, prof, pairs)}
    rows = []
    for x, y in pairs:
        r = ours[(x, y)]
        rows.append({"a": ds.name(x), "b": ds.name(y), "squidpy_z": round(float(z[cats.index(x), cats.index(y)]), 3),
                     "clq_a_to_b": r["clq_a_to_b"], "clq_b_to_a": r["clq_b_to_a"], "null_z": r["null_z"],
                     "category": r["category"]})
    df = pd.DataFrame(rows).dropna(subset=["clq_a_to_b"])
    sym_clq = np.sqrt(df["clq_a_to_b"].astype(float) * df["clq_b_to_a"].astype(float))
    strong = df[df["squidpy_z"] >= 10]
    result = {"dataset": a.dataset, "level": a.level, "n_types": len(top), "n_pairs": len(df),
              "spearman_squidpy_z_vs_clq": round(float(spearmanr(df["squidpy_z"], sym_clq).statistic), 3),
              "squidpy_strong_pairs": len(strong),
              "of_which_clq_above_1": int((np.sqrt(strong["clq_a_to_b"] * strong["clq_b_to_a"]) > 1).sum()),
              "rows": rows}
    (HERE / "squidpy_crosscheck.json").write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n")
    print(json.dumps({k: v for k, v in result.items() if k != "rows"}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
