import json
from pathlib import Path

import pandas as pd

from cell_positions import scoring

H5AD = "datasets/data/converted/yao2023-wmb-merfish.h5ad"
CAL = "datasets/yao2023-wmb-merfish/colocation/calibration.supertype.json"
ds = scoring.load_dataset(Path(H5AD), Path("datasets/data"), "supertype")
names = scoring._terms(ds).names_at(ds.parcellation_index, "structure")
cal = json.loads(Path(CAL).read_text())
for acc in ("CS20230722_SUPT_0872", "CS20230722_SUPT_0655"):
    t = next(x for x in cal["types"] if x["accession"] == acc)
    m = (ds.types == acc) & ds.has_ccf
    print(ds.name(acc), "reliable_um", t["reliable_um"], "CCF cells", int(m.sum()))
    print("  ", pd.Series(names[m]).value_counts(normalize=True).head(8).round(3).to_dict())
    print("   sections:", pd.Series(ds.sections[m]).nunique() if hasattr(ds, "sections") else "?")
