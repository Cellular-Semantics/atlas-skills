"""Which types have cells in LGd: share of each type in LGd, and enrichment over all cells. Then profiles of the top ones."""
import contextlib
import io
import json
from pathlib import Path

import pandas as pd

from cell_positions import scoring
from cell_positions.cli import main

S = Path(__file__).parent
H5AD = "datasets/data/converted/yao2023-wmb-merfish.h5ad"
REGION = "LGd"

for level in ("supertype", "cluster"):
    ds = scoring.load_dataset(Path(H5AD), Path("datasets/data"), level)
    names = scoring._terms(ds).names_at(ds.parcellation_index, "structure")
    df = pd.DataFrame({"type": ds.types[ds.has_ccf].astype(str), "region": names[ds.has_ccf]})
    df["in"] = df["region"] == REGION
    base = df["in"].mean()
    g = df.groupby("type")["in"].agg(n="size", n_in="sum", frac="mean")
    g["enrich"] = g["frac"] / base
    total_in = int(df["in"].sum())
    g["share_of_region"] = g["n_in"] / total_in
    main_region = df.groupby("type")["region"].agg(lambda s: s.value_counts().index[0])
    g["main"] = main_region
    g["label"] = [ds.name(t) for t in g.index]
    g["gaba"] = g["label"].str.contains("Gaba")
    print(f"\n== {level}: {total_in} cells in {REGION} ({base:.4%} of CCF cells)")
    print("-- types making up the region (top 10 by cells in LGd)")
    for t, r in g.sort_values("n_in", ascending=False).head(10).iterrows():
        print(f"   {r.label:40} in={r.n_in:5}/{r.n:6} frac={r.frac:.3f} share={r.share_of_region:.3f} main={r.main}")
    print("-- GABAergic types with >=20 cells in LGd, by fraction in LGd")
    gg = g[g.gaba & (g.n_in >= 20)].sort_values("frac", ascending=False)
    for t, r in gg.head(15).iterrows():
        print(f"   {r.label:40} in={r.n_in:5}/{r.n:6} frac={r.frac:.3f} enrich={r.enrich:6.1f} main={r.main}")
    g.to_csv(S / f"census_lgd_{level}.csv")
    top = list(gg[gg.n >= 50].head(6).index)
    if top:
        out = S / f"census_lgd_{level}_profiles.json"
        with contextlib.redirect_stdout(io.StringIO()):
            rc = main(["region-profile", H5AD, "--level", level, "--type", *top, "--region", REGION, "-o", str(out)])
        print("-- profiles against LGd, exit", rc)
        for r in json.loads(out.read_text())["rows"]:
            print(f"   {r['label']:40} verdict={r['verdict']:32} inside={r.get('fraction_inside')} "
                  f"tail={r.get('n_registration_tail')} decay={r.get('tail_decay_um')} "
                  f"secondary={[(s['region'], s['n_cells']) for s in r.get('secondary_regions', [])]}")
