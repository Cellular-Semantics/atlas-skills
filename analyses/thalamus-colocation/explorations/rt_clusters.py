import contextlib
import io
import json
from pathlib import Path

import numpy as np
import pandas as pd

from cell_positions import scoring
from cell_positions.cli import main

OUT = Path(__file__).parent / "rt_clusters.json"
H5AD = "datasets/data/converted/yao2023-wmb-merfish.h5ad"
CLUSTERS = [f"{n} RT-ZI Gnb3 Gaba_5" for n in (1600, 1601, 1602, 1603, 1604)]

with contextlib.redirect_stdout(io.StringIO()):
    rc = main(["region-profile", H5AD, "--level", "cluster", "--type", *CLUSTERS, "--region", "RT", "-o", str(OUT)])
assert rc == 0, rc
doc = json.loads(OUT.read_text())
print("profile_id", doc["profile_id"])

ds = scoring.load_dataset(Path(H5AD), Path("datasets/data"), "cluster")
names = scoring._terms(ds).names_at(ds.parcellation_index, "structure")
for r in doc["rows"]:
    m = (ds.types == r["type"]) & ds.has_ccf
    where = pd.Series(names[m]).value_counts().head(5).to_dict()
    ccf = ds.ccf_um[m]
    print(f"{r['label']:24} n={r['n_total']:5} verdict={r['verdict']:32} inside={r['fraction_inside']:.3f} "
          f"tail={r['n_registration_tail']:4} decay={r['tail_decay_um']} bg={r['n_background']:3} "
          f"enrich={r['inside_enrichment']:.0f} main={r['main_region']}")
    print(f"    AP median {np.median(ccf[:, 0]):.0f} (IQR {np.percentile(ccf[:, 0], 25):.0f}-{np.percentile(ccf[:, 0], 75):.0f}) "
          f"DV {np.median(ccf[:, 1]):.0f} | ML {np.median(ccf[:, 2]):.0f} | regions {where}")
