"""Run an HDCA worktable slice through ontomap and score it per rule path.

The worktable is a curator's output in the same shape ontomap produces, so the
adapter is mostly a column rename. Two gold-normalisation rules are applied and
both are deliberate:

- **A multi-valued sex id is a gold error.** 37 rows carry
  `PATO:0000383|PATO:0000384`. One row cannot have two sexes; the correct
  output is no term plus a mixed flag, which is what ontomap produces. These
  are scored as "expect a refusal", not as an expected term.
- **`row_status` is not a verdict on the mapping.** 162 of 235 `needs_review`
  rows are flagged by the *stage* column, and 152 have both terms assigned
  anyway. Scoring is stratified by the curator's own rule instead: the exact
  and composite-ancestor rules are solid gold, the broad/token-set/publication
  -organ rules are soft gold where a disagreement may be a gold gap.

Usage:  python evals/hdca_harness.py evals/fixtures/hdca_dev.csv
"""

from __future__ import annotations

import csv
import json
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

SOLID_TISSUE = {"R1_exact_label", "R2_normalised_label", "R4a_composite_ancestor",
                "C_curated_exact"}
SOLID_STAGE = {"S2_week_pf", "S1_carnegie"}
# The curator's stage rules whose correct output is a refusal, not a term.
REFUSAL_STAGE = {"S5_vague", "S4_multi_value", "S0_unmappable"}

CONFIG = {
    "fields": {
        "sex": ["raw_sex"],
        "stage": [{"column": "raw_stage"}, {"column": "raw_age"}],
        "tissue": [{"column": "raw_tissue"}],
    }
}


def text(row, field):
    return (row.get(field) or "").strip()


def main(path: str, ontomap: str) -> int:
    with open(path, encoding="utf-8-sig") as fh:
        rows = list(csv.DictReader(fh))
    work = Path(tempfile.mkdtemp(prefix="hdca-"))

    with (work / "input.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["raw_sex", "raw_stage", "raw_age", "raw_tissue"])
        for row in rows:
            writer.writerow([text(row, f) for f in
                             ("raw_sex", "raw_stage", "raw_age", "raw_tissue")])

    gold = {}
    for i, row in enumerate(rows):
        entry = {}
        for field, column in (("tissue", "tissue_term_id"), ("stage", "stage_term_id"),
                              ("sex", "sex_term_id")):
            value = text(row, column)
            if not value:
                continue
            if "|" in value:
                entry[field] = "__REFUSE__"   # gold error; a refusal is correct
            else:
                entry[field] = value
        if text(row, "stage_rule") in REFUSAL_STAGE:
            entry["stage"] = "__REFUSE__"
        gold[str(i)] = entry
    (work / "gold.json").write_text(json.dumps({"complete": False, "rows": gold}))
    (work / "config.json").write_text(json.dumps(CONFIG))

    def run(*args):
        out = subprocess.run([ontomap, *args], capture_output=True, text=True)
        if out.returncode not in (0, 2):
            sys.exit(f"{' '.join(args)} failed:\n{out.stderr[:2000]}")
        return out

    run("extract", str(work / "input.csv"), "--config", str(work / "config.json"),
        "--out", str(work / "e.json"))
    run("map", str(work / "e.json"), "--config", str(work / "config.json"),
        "--out", str(work / "m.json"))
    mapped = json.loads((work / "m.json").read_text())["records"]

    report(rows, mapped, gold)
    print(f"\nartifacts: {work}")
    return 0


def report(source, mapped, gold):
    for field, solid, rule_column in (("tissue", SOLID_TISSUE, "tissue_rule"),
                                      ("stage", SOLID_STAGE, "stage_rule"),
                                      ("sex", None, None)):
        buckets = defaultdict(Counter)
        misses = []
        for i, record in enumerate(mapped):
            want = gold[str(i)].get(field)
            if want is None:
                continue
            got = (record.get("mapped") or {}).get(field, {})
            curator_rule = text(source[i], rule_column) if rule_column else "-"
            tier = ("refusal_expected" if want == "__REFUSE__"
                    else "solid" if (solid is None or curator_rule in solid) else "soft")
            candidates = {c.get("id") for c in (got.get("candidates") or [])}
            if want == "__REFUSE__":
                outcome = "correct" if got.get("term_id") is None else "wrong"
            elif got.get("term_id") == want:
                outcome = "correct"
            elif got.get("term_id") is None:
                # Declining and handing over a candidate set containing the
                # curator's term is the designed behaviour for every rule the
                # curator themselves marked as judgement. Scoring it as wrong
                # measures the absence of a judge, not the quality of the code.
                outcome = "deferred_gold_in_candidates" if want in candidates else "deferred_gold_missing"
            else:
                outcome = "wrong"
            buckets[tier][outcome] += 1
            if outcome in ("wrong", "deferred_gold_missing") and len(misses) < 10:
                misses.append((text(source[i], f"raw_{field}") or text(source[i], "raw_age"),
                               curator_rule, got.get("rule"), got.get("term_id"), want))
        total = sum(sum(c.values()) for c in buckets.values())
        hits = sum(c["correct"] for c in buckets.values())
        deferred_ok = sum(c["deferred_gold_in_candidates"] for c in buckets.values())
        wrong = sum(c["wrong"] for c in buckets.values())
        lost = sum(c["deferred_gold_missing"] for c in buckets.values())
        print(f"\n=== {field}: {hits}/{total} assigned-correct, {deferred_ok} deferred with "
              f"the curator's term in the candidate set, {wrong} WRONG, {lost} lost")
        for tier in ("solid", "soft", "refusal_expected"):
            c = buckets.get(tier)
            if c:
                print(f"    {tier:18} correct={c['correct']:3} deferred_ok={c['deferred_gold_in_candidates']:3} "
                      f"wrong={c['wrong']:3} lost={c['deferred_gold_missing']:3}")
        for raw, crule, orule, got_id, want in misses:
            print(f"      {raw[:34]!r:36} curator={crule:26} ontomap={str(orule)[:22]:24} "
                  f"got={got_id} want={want}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "ontomap")
