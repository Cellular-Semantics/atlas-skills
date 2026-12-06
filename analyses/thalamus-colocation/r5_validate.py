"""Check report 5's one-brain verdicts against what two brains say.

    packages/cell-positions/.venv/bin/python analyses/thalamus-colocation/r5_validate.py

Report 5 judges a shift from one brain, by how it varies between sections.
Where two datasets have a type with the same main structure, they give a
reference that does not use that test: registration differs between brains,
biology and the CCF boundary do not.

- registration (reference): aligned in one brain, shifted in the other. The
  shifted brain's row should be registration_corrected.
- persistent (reference): shifted in both, the mean CCF directions agreeing
  (cosine at least AGREE_COS); or across the boundary in both. The rows should
  be systematic_offset or across_boundary.

Shifted in both with disagreeing directions is left out: it may be
registration in both. Reads results/r5_shift.json; writes
results/r5_validate.json.
"""

from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from common import read, write

AGREE_COS = 0.5
SHIFTED = {"registration_corrected", "systematic_offset", "corrected_unverified"}


def main() -> int:
    doc = read("r5_shift.json")
    by = {(r["dataset"], r["type"]): r for r in doc["rows"]}
    pairs = []
    for (d, t), r in by.items():
        for o in doc["rows"]:
            if o["type"] != t or o["dataset"] <= d or o["main_structure"] != r["main_structure"]:
                continue
            pairs.append((r, o))
    cases = []
    for a, b in pairs:
        va, vb = a["verdict"], b["verdict"]
        if "not_discrete" in (va, vb):
            continue
        if {va, vb} & {"aligned"} and ({va, vb} & SHIFTED):
            shifted = b if va == "aligned" else a
            cases.append(("registration", shifted))
        elif va in SHIFTED and vb in SHIFTED:
            da, db = a["mean_direction_ccf"], b["mean_direction_ccf"]
            if da is None or db is None:
                continue
            cos = float(np.dot(da, db))
            if cos >= AGREE_COS:
                cases += [("persistent", a), ("persistent", b)]
        elif va == vb == "across_boundary":
            cases += [("persistent", a), ("persistent", b)]
    table = Counter((ref, r["verdict"]) for ref, r in cases)
    for (ref, v), n in sorted(table.items()):
        print(f"{n:4d}  reference {ref:12s} one-brain {v}")
    rows = [{"reference": ref, "dataset": r["dataset"], "type": r["type"], "label": r["label"],
             "main_structure": r["main_structure"], "verdict": r["verdict"], "purity0": r["purity0"],
             "purity_shifted": r["purity_shifted"], "shift_median_um": r["shift_median_um"],
             "moved_frac": r["moved_frac"], "direction_consistency": r["direction_consistency"]}
            for ref, r in cases]
    write("r5_validate.json", {"agree_cos": AGREE_COS, "n_pairs": len(pairs),
                               "table": [{"reference": k[0], "verdict": k[1], "n": n} for k, n in table.items()],
                               "rows": rows})
    return 0


if __name__ == "__main__":
    sys.exit(main())
