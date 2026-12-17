#!/usr/bin/env python3
"""Build ``uberon-hdca.json``: the curator-agreed Uberon answers, as gold.

    uv run --with xlrd python3 evals/onto-mapping/gold/build_uberon_hdca.py
    uv run --with xlrd python3 evals/onto-mapping/gold/build_uberon_hdca.py --check

The source is ``docs/hdca-fetal-tissue/results-opus-scored.xls``: 49 records
that Opus mapped with the skill, each scored by a curator (``agree`` 1, 0, ``?``
or blank). A record becomes a gold case only when the curator put ``1``: 42 of
49. The term the curator agreed with is the gold answer; an agreed record that
Opus left unmapped (U043) is gold *unresolved*. The record itself is taken
verbatim from ``review-sheet.tsv``, the same columns the skill is shown.

What this gold is, and is not:

- It is one curator's agreement with one model's answer. A different term the
  curator might equally have accepted counts as wrong here, because no
  alternatives were recorded. Scores are a lower bound on "acceptable".
- The 42 are not a sample of the 181 descriptions: the Opus run was stopped
  part way, so `braun`, `bayraktar`, `haniffa` and `lorenzi` dominate, and 8
  of 21 publications are absent.
- Agreement on Opus's answer favours answers that look like Opus's. Read a
  model comparison on this set with that in mind.

``--check`` rebuilds in memory and fails if the committed file differs.
"""
from __future__ import annotations

import argparse
import csv
import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[2]
CORPUS = ROOT / "docs" / "hdca-fetal-tissue"
SCORED = CORPUS / "results-opus-scored.xls"
SHEET = CORPUS / "review-sheet.tsv"
OUT = HERE / "uberon-hdca.json"

#: The columns of the review sheet the skill is shown, verbatim.
RECORD_COLUMNS = ("publication_id", "tissue_obs", "tissue_dataset_metadata",
                  "tissue_study_level", "tissue_caveat", "libraries", "donors",
                  "n_cells", "stages")


def _cell(v) -> str:
    """xlrd gives floats for numbers; the sheet's ids and flags are strings."""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).strip()


def build() -> dict:
    import xlrd

    sheet = {r["unit_id"]: r for r in csv.DictReader(SHEET.open(), delimiter="\t")}
    ws = xlrd.open_workbook(str(SCORED)).sheet_by_index(0)
    hdr = [str(h) for h in ws.row_values(0)]
    rows = [dict(zip(hdr, (_cell(v) for v in ws.row_values(i)), strict=True))
            for i in range(1, ws.nrows)]
    cases = []
    for r in rows:
        if r["agree"] != "1":
            continue
        uid = r["unit_id"]
        curie = r["mapped_curie"] or None
        case = {
            "id": uid,
            "record": {c: sheet[uid][c] for c in RECORD_COLUMNS},
            "accepted": [curie] if curie else [],
            "gold_label": r["mapped_label"] or None,
            "curator_note": r["reviewer_note"] or None,
            "tiers": ["agreed"],
        }
        if not curie:
            case["expect_unresolved"] = True
        cases.append(case)
    cases.sort(key=lambda c: c["id"])
    verdicts = {}
    for r in rows:
        verdicts[r["agree"] or "blank"] = verdicts.get(r["agree"] or "blank", 0) + 1
    return {
        "about": {
            "set": "uberon-hdca",
            "source": "docs/hdca-fetal-tissue/results-opus-scored.xls (curator verdicts) "
                      "and review-sheet.tsv (records, verbatim)",
            "rule": "a record is gold only when the curator's agree is 1; its gold answer "
                    "is the term agreed with, or unresolved where none was given",
            "verdicts_in_source": dict(sorted(verdicts.items())),
            "tiers": {"agreed": "every curator-agreed record"},
            "limits": [
                "one curator agreeing with one model's answer; alternatives the curator "
                "might accept were not recorded, so a score is a lower bound",
                "not a sample of the 181 descriptions: the source run was stopped part way",
                "agreement was with Opus's answers, which favours answers like Opus's",
            ],
            "built_by": "evals/onto-mapping/gold/build_uberon_hdca.py",
        },
        "cases": cases,
    }


def render(data: dict) -> str:
    return json.dumps(data, indent=1, ensure_ascii=False) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args(argv)
    text = render(build())
    if args.check:
        if not OUT.exists() or OUT.read_text() != text:
            print(f"{OUT} is stale; rebuild it", file=sys.stderr)
            return 1
        print("ok")
        return 0
    OUT.write_text(text)
    print(f"wrote {OUT.relative_to(ROOT)}: {len(json.loads(text)['cases'])} cases")
    return 0


if __name__ == "__main__":
    sys.exit(main())
