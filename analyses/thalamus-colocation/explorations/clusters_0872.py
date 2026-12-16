import contextlib
import io
import json
from pathlib import Path

import numpy as np
import pandas as pd

from cell_positions import scoring
from cell_positions.cli import main

S = Path(__file__).parent
H5AD = "datasets/data/converted/yao2023-wmb-merfish.h5ad"
sup = scoring.load_dataset(Path(H5AD), Path("datasets/data"), "supertype")
clu = scoring.load_dataset(Path(H5AD), Path("datasets/data"), "cluster")
names = scoring._terms(clu).names_at(clu.parcellation_index, "structure")

m = sup.types == "CS20230722_SUPT_0872"
accs, counts = np.unique(clu.types[m], return_counts=True)
print("clusters of 0872:")
for a, n in zip(accs, counts):
    mm = (clu.types == a) & clu.has_ccf
    print(f"  {clu.name(a):34} {a}  cells {n:4}  CCF {int(mm.sum()):4}  ",
          pd.Series(names[mm]).value_counts(normalize=True).head(5).round(3).to_dict())

out = S / "clusters_0872_lgd.json"
with contextlib.redirect_stdout(io.StringIO()):
    rc = main(["region-profile", H5AD, "--level", "cluster", "--type", *accs, "--region", "LGd", "-o", str(out)])
print("exit", rc)
for r in json.loads(out.read_text())["rows"]:
    print(f"{r['label']:34} n={r['n_total']:4} verdict={r['verdict']:32} inside={r.get('fraction_inside')} "
          f"tail={r.get('n_registration_tail')} decay={r.get('tail_decay_um')} enrich={r.get('inside_enrichment')} "
          f"main={r.get('main_region')} secondary={[(s['region'], s['n_cells']) for s in r.get('secondary_regions', [])]}"
          f" reason={r.get('reason', '')}")
