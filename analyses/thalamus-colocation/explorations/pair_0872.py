import contextlib
import io
import json
from pathlib import Path

import numpy as np

from cell_positions import scoring
from cell_positions.cli import main

S = Path(__file__).parent
H5AD = "datasets/data/converted/yao2023-wmb-merfish.h5ad"
CAL = "datasets/yao2023-wmb-merfish/colocation/calibration.supertype.json"

sup = scoring.load_dataset(Path(H5AD), Path("datasets/data"), "supertype")
clu = scoring.load_dataset(Path(H5AD), Path("datasets/data"), "cluster")
m2650 = clu.types == "CS20230722_CLUS_2650"
print("2650:", clu.name("CS20230722_CLUS_2650"), int(m2650.sum()), "cells; supertypes:",
      {sup.name(k): int(v) for k, v in zip(*np.unique(sup.types[m2650], return_counts=True))})
m0655 = sup.types == "CS20230722_SUPT_0655"
print("0655 cells:", int(m0655.sum()), "same cells as 2650:", bool((m0655 == m2650).all()))
print("0872:", sup.name("CS20230722_SUPT_0872"), int((sup.types == "CS20230722_SUPT_0872").sum()), "cells")

out = S / "pair_0872.json"
with contextlib.redirect_stdout(io.StringIO()):
    rc = main(["score", H5AD, "--calibration", CAL, "--pair", "CS20230722_SUPT_0872", "CS20230722_SUPT_0655",
               "--layer", "1", "2", "-o", str(out)])
print("exit", rc)
for r in json.loads(out.read_text())["rows"]:
    print(json.dumps({k: v for k, v in r.items() if k not in ("profile_id", "dataset_id")}, ensure_ascii=False))
