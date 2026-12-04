#!/usr/bin/env python3
"""What the distance-from-region profiles say across all types: tail length and multi_region spot-checks.

    packages/cell-positions/.venv/bin/python evals/cell-positions/region_report.py yao2023-wmb-merfish

Reads datasets/<id>/colocation/region_profiles.supertype.json (run_colocation.py
writes it) and writes region_report.supertype.json beside it:

- verdict counts;
- the registration tail's decay length over types whose verdict is confined
  or confined_with_registration_tail, overall and by the CCF division of
  their main region, to answer whether registration error is uniform;
- a spot-check of the 10 multi_region types with most secondary cells: do
  their main and secondary regions appear among the region acronyms in the
  taxonomy's own name for the type (WMB names carry them, e.g.
  "PVpo-VMPO-MPN Hmx2 Gaba_5")? A secondary region named in the type's name
  is support from the taxonomy itself; one that is not needs the literature.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd

from cell_positions.regions import CcfTerms

ROOT = Path(__file__).resolve().parents[2]
TERMS = "datasets/data/metadata/Allen-CCF-2020/20230630/"


def name_regions(name: str) -> set[str]:
    """Region-like tokens in a WMB type name: '0633 MH Tac2 Glut_2' -> {'MH', 'Tac2', ...}."""
    body = re.sub(r"^\d+\s+", "", name)
    body = re.sub(r"_\d+$", "", body)
    return {t for part in body.split() for t in part.split("-") if t}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("dataset")
    ap.add_argument("--level", default="supertype")
    a = ap.parse_args()
    src = ROOT / "datasets" / a.dataset / "colocation" / f"region_profiles.{a.level}.json"
    doc = json.loads(src.read_text())
    rows = doc["rows"]
    terms = CcfTerms.from_files(ROOT / TERMS / "parcellation_to_parcellation_term_membership.csv",
                                ROOT / TERMS / "parcellation_term.csv")
    division = {}
    for levels in terms.by_index.values():
        if "structure" in levels and "division" in levels:
            division[levels["structure"][1]] = levels["division"][1]

    confined = [r for r in rows if r["verdict"] in ("confined", "confined_with_registration_tail")
                and r.get("tail_decay_um") is not None]
    tails = pd.DataFrame({"tail": [r["tail_decay_um"] for r in confined],
                          "division": [division.get(r.get("region_acronym"), "?") for r in confined]})
    by_div = (tails.groupby("division")["tail"]
              .agg(n="count", median="median", q25=lambda s: s.quantile(0.25), q75=lambda s: s.quantile(0.75))
              .round(1).sort_values("n", ascending=False))
    by_div = by_div[by_div["n"] >= 5]

    multi = sorted((r for r in rows if r["verdict"] == "multi_region"), key=lambda r: -r["n_secondary"])
    spot = []
    for r in multi[:10]:
        toks = name_regions(r["label"])
        sec = [s["region"] for s in r["secondary_regions"]]
        spot.append({"type": r["type"], "label": r["label"], "main_region": r.get("region_acronym"),
                     "fraction_inside": r["fraction_inside"],
                     "secondary": [{"region": s["region"], "fraction_of_type": s["fraction_of_type"],
                                    "in_type_name": s["region"] in toks} for s in r["secondary_regions"][:4]],
                     "main_in_type_name": r.get("region_acronym") in toks,
                     "any_secondary_in_type_name": any(s in toks for s in sec),
                     "confidence_inside_median": r.get("confidence_inside_median"),
                     "confidence_far_median": r.get("confidence_far_median")})
    report = {
        "dataset_id": doc["dataset_id"], "profile_id": doc["profile_id"], "level": doc["level"],
        "n_types": len(rows), "verdicts": dict(Counter(r["verdict"] for r in rows)),
        "tail_decay_um": {"n_types": len(tails), "median": round(float(tails["tail"].median()), 1),
                          "q25": round(float(tails["tail"].quantile(0.25)), 1),
                          "q75": round(float(tails["tail"].quantile(0.75)), 1),
                          "by_division": by_div.reset_index().to_dict(orient="records")},
        "multi_region_spot_check": spot,
        "spot_check_named_in_taxonomy": sum(1 for s in spot if s["any_secondary_in_type_name"]),
    }
    out = src.with_name(f"region_report.{a.level}.json")
    out.write_text(json.dumps(report, indent=1, ensure_ascii=False, default=lambda o: o.item() if isinstance(o, np.generic) else str(o)) + "\n")
    print(json.dumps({k: report[k] for k in ("n_types", "verdicts", "tail_decay_um", "spot_check_named_in_taxonomy")},
                     indent=1, ensure_ascii=False, default=str))
    for s in spot:
        print(s["label"], "| main", s["main_region"], s["fraction_inside"], "| secondary",
              [(x["region"], x["fraction_of_type"], x["in_type_name"]) for x in s["secondary"]])
    return 0


if __name__ == "__main__":
    sys.exit(main())
