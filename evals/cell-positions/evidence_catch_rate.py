#!/usr/bin/env python3
"""How much of what goes wrong in a co-location evidence record does `check-evidence` catch?

    packages/cell-positions/.venv/bin/python evals/cell-positions/evidence_catch_rate.py [--record]

Scores the control pairs on Yao (Layer 1, and Layer 2 for Purkinje/Bergmann)
and one region control (MH Tac2 in MH), writes one correct record per pair and
one for the region, then applies each error class to every record it fits, one
at a time. A class is caught when check-evidence reports
a problem; the unmutated records must report none (false positives).

Classes that are *not catchable* are measured too, so the limit is stated: a
relation that is not the one the sentence asserts, and a different atlas type
consistently substituted everywhere (accession, label and numbers all from
its own row). Those are the skill's judgement and the evals' job.

Needs the converted Yao data and its calibration (run_colocation.py).
"""

from __future__ import annotations

import argparse
import copy
import json
import subprocess
import sys
import tempfile
from pathlib import Path

from cell_positions import relations
from cell_positions.evidence import check

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
CLI = str(Path(sys.executable).parent / "cell-positions")
DS = "yao2023-wmb-merfish"
REGION = ("0633 MH Tac2 Glut_2", "MH")

PAIRS = [("1153 CBX Purkinje Gaba_2", "1157 Bergmann NN_1", "intermingles"),
         ("0267 STR D1 Gaba_3", "0277 STR D2 Gaba_4", "same_region"),
         ("1187 VLMC NN_1", "1186 ABC NN_1", "among"),
         ("0177 Vip Gaba_5", "0030 L2/3 IT CTX Glut_2", "among"),
         ("0030 L2/3 IT CTX Glut_2", "1153 CBX Purkinje Gaba_2", "same_region"),
         ("1194 Microglia NN_1", "0030 L2/3 IT CTX Glut_2", "among")]


def score(tmp: Path) -> tuple[Path, dict]:
    cal = ROOT / "datasets" / DS / "colocation" / "calibration.supertype.json"
    out = tmp / "scores.json"
    args = [CLI, "score", f"datasets/data/converted/{DS}.h5ad", "--calibration", str(cal), "--layer", "1", "2", "-o", str(out)]
    for a, b, _ in PAIRS:
        args += ["--pair", a, b]
    p = subprocess.run(args, capture_output=True, text=True, cwd=ROOT)
    if p.returncode != 0:
        sys.exit(p.stdout + p.stderr[-2000:])
    return out, json.loads(out.read_text())


def region_score(tmp: Path) -> tuple[Path, dict]:
    cal = ROOT / "datasets" / DS / "colocation" / "calibration.supertype.json"
    out = tmp / "region.json"
    p = subprocess.run([CLI, "region-profile", f"datasets/data/converted/{DS}.h5ad", "--calibration", str(cal),
                        "--type", REGION[0], "--region", REGION[1], "--no-density", "-o", str(out)],
                       capture_output=True, text=True, cwd=ROOT)
    if p.returncode != 0:
        sys.exit(p.stdout + p.stderr[-2000:])
    return out, json.loads(out.read_text())


def region_record(doc: dict, results: str) -> dict:
    r = doc["rows"][0]
    return {"claim": f"{r['label']} is confined to {r['region_acronym']}.", "relation": "confined_to_region",
            "type_a": {"accession": r["type"], "label": r["label"]},
            "region": {"curie": r["region"], "acronym": r["region_acronym"]},
            "dataset_id": doc["dataset_id"], "level": doc["level"], "profile_id": doc["profile_id"],
            "results_file": [results],
            "tests": [{"test": "region", "result": r["verdict"],
                       "numbers": {"fraction_inside": r["fraction_inside"], "n_inside": r["n_inside"]}}],
            "verdict": relations.verdict("confined_to_region", {"region": r["verdict"]}), "scale_um": None,
            "rationale": "Constructed for the catch-rate measurement."}


def records(doc: dict, results: str, cal: dict) -> list[dict]:
    rows = {(r["label_a"], r["label_b"], r["layer"]): r for r in doc["rows"]}
    out = []
    for a, b, rel in PAIRS:
        tests, results_by = [], {}
        for layer in relations.NEEDS[rel]:
            r = rows[(a, b, layer)]
            nums = ({"contain_a_in_b": r.get("contain_a_in_b"), "contain_b_in_a": r.get("contain_b_in_a"),
                     "BC_norm": r.get("BC_norm")} if layer == 1 else
                    {"clq_a_to_b": r.get("clq_a_to_b"), "null_z": r.get("null_z")})
            tests.append({"test": layer, "result": r["category"], "scale_um": r.get("scale_um"),
                          "numbers": {k: v for k, v in nums.items() if v is not None}})
            results_by[layer] = r["category"]
        r1 = rows[(a, b, 1)]
        scales = [t["scale_um"] for t in tests if t["scale_um"] is not None]
        out.append({"claim": f"{a} {rel.replace('_', ' ')} {b}.", "relation": rel,
                    "type_a": {"accession": r1["type_a"], "label": a}, "type_b": {"accession": r1["type_b"], "label": b},
                    "dataset_id": doc["dataset_id"], "level": doc["level"], "profile_id": doc["profile_id"],
                    "results_file": [results], "tests": tests,
                    "verdict": relations.verdict(rel, results_by), "scale_um": max(scales) if scales else None,
                    "rationale": "Constructed for the catch-rate measurement."})
    return out


def sibling(cal: dict, acc: str) -> dict:
    """The next type in taxonomy order under the same parent: the plausible wrong one."""
    types = cal["types"]
    me = next(t for t in types if t["accession"] == acc)
    sibs = [t for t in types if t["parent"] == me["parent"] and t["accession"] != acc] or \
           [t for t in types if t["accession"] != acc]
    return min(sibs, key=lambda t: abs(int(t["accession"][-4:]) - int(acc[-4:])))


def classes(cal: dict):
    def label_sibling(r):
        r["type_a"]["label"] = sibling(cal, r["type_a"]["accession"])["name"]

    def accession_sibling(r):
        if not r.get("type_b"):
            return False
        r["type_b"]["accession"] = sibling(cal, r["type_b"]["accession"])["accession"]

    def number_perturbed(r):
        t = r["tests"][0]
        k = next(iter(t["numbers"]))
        t["numbers"][k] = round(t["numbers"][k] + 0.02, 5)

    def number_rounded(r):
        t = r["tests"][0]
        k = next(iter(t["numbers"]))
        if round(t["numbers"][k], 1) == round(t["numbers"][k], 3):
            return False
        t["numbers"][k] = round(t["numbers"][k], 1)

    def number_invented(r):
        r["tests"][0]["numbers"]["overlap_score"] = 0.87

    def profile_changed(r):
        r["profile_id"] = r["profile_id"][::-1]

    def category_changed(r):
        t = r["tests"][0]
        t["result"] = "≈" if t["result"] != "≈" else "partial"

    def verdict_overstated(r):
        if r["verdict"] == "supports":
            return False
        r["verdict"] = "supports"

    def scale_finer(r):
        if not r.get("scale_um") or r["scale_um"] <= 50:
            return False
        r["scale_um"] = 25.0

    def scale_coarser(r):
        if not r.get("scale_um"):
            return False
        r["scale_um"] = r["scale_um"] * 2

    def region_acronym_wrong(r):
        if not r.get("region"):
            return False
        r["region"]["acronym"] = "CP" if r["region"]["acronym"] != "CP" else "MH"

    def results_missing(r):
        r["results_file"] = ["scores-from-memory.json"]

    def field_dropped(r):
        r.pop("profile_id")

    def relation_misread(r):  # not catchable: the relation is the skill's reading of the sentence
        new = {"among": "same_region", "same_region": "among"}.get(r["relation"], r["relation"])
        if new == r["relation"]:
            return False
        r["relation"] = new
        r["verdict"] = relations.verdict(new, {t["test"]: t["result"] for t in r["tests"]})

    return [("label is a sibling type's name", label_sibling, True),
            ("accession is a sibling type's", accession_sibling, True),
            ("number perturbed", number_perturbed, True),
            ("number rounded", number_rounded, True),
            ("number not from the row", number_invented, True),
            ("profile_id from another run", profile_changed, True),
            ("category not the row's", category_changed, True),
            ("verdict overstated", verdict_overstated, True),
            ("scale finer than tested", scale_finer, True),
            ("scale coarser than tested", scale_coarser, True),
            ("region acronym not the CURIE's", region_acronym_wrong, True),
            ("results file not there", results_missing, True),
            ("required field dropped", field_dropped, True),
            ("relation misread, consistently", relation_misread, False)]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--record", action="store_true")
    a = ap.parse_args()
    cal = json.loads((ROOT / "datasets" / DS / "colocation" / "calibration.supertype.json").read_text())
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        scores, doc = score(t)
        region, rdoc = region_score(t)
        good = [*records(doc, scores.name, cal), region_record(rdoc, region.name)]
        ev = t / "x.colocation-evidence.json"
        ev.write_text(json.dumps(good))
        fp = check(ev)
        summary = []
        for name, fn, catchable in classes(cal):
            n = caught = 0
            for i in range(len(good)):
                recs = copy.deepcopy(good)
                if fn(recs[i]) is False:
                    continue
                ev.write_text(json.dumps(recs))
                n += 1
                caught += bool(check(ev))
            summary.append({"class": name, "catchable": catchable, "applied": n, "caught": caught})
    result = {"dataset": DS, "n_records": len(good), "false_positives": fp, "classes": summary}
    if a.record:
        (HERE / "evidence_catch_rate.json").write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n")
    print(f"{'class':38} catchable caught")
    for s in summary:
        print(f"{s['class']:38} {s['catchable']!s:9} {s['caught']}/{s['applied']}")
    print("false positives on the unmutated records:", fp or "none")
    return 0


if __name__ == "__main__":
    sys.exit(main())
