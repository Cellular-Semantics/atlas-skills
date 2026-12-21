"""Score one type against every other type at the same level (Layer 1), then Layer 2 for the top hits."""
import contextlib
import io
import json
import sys
import time
from pathlib import Path

from cell_positions.cli import main

S = Path(__file__).parent
H5AD = "datasets/data/converted/yao2023-wmb-merfish.h5ad"
CAL = "datasets/yao2023-wmb-merfish/colocation/calibration.supertype.json"
START = sys.argv[1] if len(sys.argv) > 1 else "0435"

cal = json.loads(Path(CAL).read_text())
types = cal["types"]
a = next(t for t in types if t["name"].startswith(START))
print("start:", a["name"], a["accession"], "reliable_um", a.get("reliable_um"), "diffuse", a.get("diffuse"))
pairs = S / "scan_pairs.tsv"
pairs.write_text("".join(f"{a['accession']}\t{t['accession']}\n" for t in types if t is not a))

out1 = S / "scan_l1.json"
t0 = time.time()
with contextlib.redirect_stdout(io.StringIO()):
    rc = main(["score", H5AD, "--calibration", CAL, "--pairs-file", str(pairs), "--layer", "1", "-o", str(out1)])
print("layer 1 exit", rc, f"{time.time() - t0:.0f} s")
doc = json.loads(out1.read_text())
rows = doc["rows"] if "rows" in doc else doc["pairs"]
print("row keys:", list(rows[0].keys()))
