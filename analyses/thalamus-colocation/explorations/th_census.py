"""Types in each thalamic nucleus, split into nucleus-specific, thalamic but multi-nucleus, and broad.

For every type with CCF cells and every structure in the TH division:
  n_in        cells of the type in the nucleus
  frac_type   n_in / all the type's CCF cells           (how much of the type is here)
  share_nuc   n_in / all cells in the nucleus           (how much of the nucleus is this type)
  enrich      frac_type / the nucleus's share of all cells
  frac_th     the type's cells anywhere in TH / all its CCF cells
  k80         number of structures (any division) holding 80% of the type's cells
A (type, nucleus) pair is listed when n_in >= MIN_IN and enrich >= MIN_ENRICH.
Category of the pair:
  specific    frac_type >= 0.5
  thalamic    frac_type < 0.5 but frac_th >= 0.7 (spread over several thalamic nuclei)
  broad       frac_th < 0.7 (most of the type is outside the thalamus)
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from cell_positions import scoring

S = Path(__file__).parent
H5AD = sys.argv[1] if len(sys.argv) > 1 else "datasets/data/converted/yao2023-wmb-merfish.h5ad"
TAG = sys.argv[2] if len(sys.argv) > 2 else "yao"
MIN_IN, MIN_ENRICH = 20, 5.0

for level in ("supertype", "cluster"):
    ds = scoring.load_dataset(Path(H5AD), Path("datasets/data"), level)
    terms = scoring._terms(ds)
    idx = ds.parcellation_index[ds.has_ccf]
    df = pd.DataFrame({"type": ds.types[ds.has_ccf].astype(str),
                       "structure": terms.names_at(idx, "structure"),
                       "division": terms.names_at(idx, "division")})
    n_all = len(df)
    type_n = df["type"].value_counts()
    frac_th = df.assign(th=df["division"] == "TH").groupby("type")["th"].mean()
    counts = df.groupby(["type", "structure"]).size()

    def k80(s):
        c = np.sort(s.to_numpy())[::-1].cumsum() / s.sum()
        return int(np.searchsorted(c, 0.8) + 1)

    k = counts.groupby(level=0).apply(k80)
    main = counts.groupby(level=0).idxmax().map(lambda t: t[1])
    nuclei = sorted(set(df.loc[(df["division"] == "TH") & (df["structure"] != "TH-unassigned"), "structure"]))
    nuc_n = df["structure"].value_counts()

    rows = []
    for (t, s), n_in in counts.items():
        if s not in nuclei:
            continue
        ft = n_in / type_n[t]
        enrich = ft / (nuc_n[s] / n_all)
        if n_in < MIN_IN or enrich < MIN_ENRICH:
            continue
        cat = "specific" if ft >= 0.5 else ("thalamic" if frac_th[t] >= 0.7 else "broad")
        label = ds.name(t)
        rows.append({"nucleus": s, "nucleus_cells": int(nuc_n[s]), "type": t, "label": label,
                     "class": label.rsplit(" ", 1)[-1].split("_")[0], "n_type": int(type_n[t]),
                     "n_in": int(n_in), "frac_type": round(ft, 3), "share_nuc": round(n_in / nuc_n[s], 3),
                     "enrich": round(enrich, 1), "frac_th": round(float(frac_th[t]), 3), "k80": int(k[t]),
                     "main": main[t], "category": cat})
    out = pd.DataFrame(rows).sort_values(["nucleus", "category", "n_in"], ascending=[True, True, False])
    out.to_csv(S / f"th_census_{TAG}_{level}.csv", index=False)

    print(f"\n===== {TAG} {level}: {len(nuclei)} thalamic structures, {len(out)} type-nucleus pairs "
          f"(n_in>={MIN_IN}, enrich>={MIN_ENRICH})")
    print(out.groupby(["category", "class"]).size().unstack(fill_value=0).to_string())
    print()
    for nuc, g in out.groupby("nucleus"):
        def fmt(c):
            x = g[g.category == c]
            return "; ".join(f"{r.label} {r.n_in} ({r.frac_type:.0%})" for r in x.itertuples()) or "-"
        neur = g[g["class"] != "NN"]
        print(f"{nuc} [{int(g.nucleus_cells.iloc[0])} cells]")
        for c in ("specific", "thalamic", "broad"):
            x = neur[neur.category == c]
            if len(x):
                print(f"   {c:9}: " + "; ".join(f"{r.label} {r.n_in} ({r.frac_type:.0%})" for r in x.head(8).itertuples())
                      + (f"; +{len(x) - 8} more" if len(x) > 8 else ""))
