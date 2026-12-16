import contextlib
import io
import json
from pathlib import Path

from cell_positions.cli import main

OUT = Path(__file__).parent
H5AD = "datasets/data/converted/yao2023-wmb-merfish.h5ad"
CAL = "datasets/yao2023-wmb-merfish/colocation/calibration.supertype.json"

for name, typ, region in [("lgd", "0655 TH Prkcd Grin2c Glut_2", "LGd"), ("rt435", "CS20230722_SUPT_0435", "RT")]:
    out = OUT / f"{name}.json"
    with contextlib.redirect_stdout(io.StringIO()):
        rc = main(["region-profile", H5AD, "--calibration", CAL, "--type", typ, "--region", region, "-o", str(out)])
    assert rc == 0, rc
    r = json.loads(out.read_text())["rows"][0]
    print(r["label"], "->", r["region_acronym"], r["region"])
    print({k: r.get(k) for k in ("verdict", "n_total", "n_inside", "fraction_inside", "n_registration_tail", "tail_decay_um",
                                 "n_background", "n_secondary", "inside_enrichment", "main_region", "main_region_enrichment",
                                 "confidence_inside_median", "confidence_far_median")})
    print("secondary", [(s["region"], s["n_cells"], s["fraction_of_type"]) for s in r["secondary_regions"]])
    print("bins", [(b["from_um"], b["to_um"], b["n_cells"], b["density_per_mm3"]) for b in r["density_profile"]
                   if b["n_cells"] and b["from_um"] is not None and -300 <= b["from_um"] < 600])
    print()
