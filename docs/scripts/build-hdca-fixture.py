# /// script
# requires-python = ">=3.11"
# ///
"""Build a test fixture from the HDCA embryonic tissue export.

The raw CSV is one row per (library, tissue field) and repeats the same handful
of tissue strings hundreds of times. What is worth keeping for testing is the
distinct strings, the publication each came from (which is what disambiguates
`Medulla` and `stroma`), the stages they appear at, and the mapping decision we
reached -- with per-donor and per-library identifiers dropped, since nothing in
a mapping test needs them.

Usage:
  uv run docs/scripts/build-hdca-fixture.py \
      embryonic_tissue_fields.csv \
      docs/hdca-embryonic-tissue-mapping.tsv \
      evals/fixtures/hdca-embryonic-tissue/gold.tsv
"""

from __future__ import annotations

import collections
import csv
import sys


def main() -> None:
    source, mapping_path, out_path = sys.argv[1:4]

    mapping = {}
    with open(mapping_path) as f:
        for row in csv.DictReader(f, delimiter="\t"):
            mapping[row["tissue_value"]] = row

    # distinct (publication, string) -> occurrences and the stages it appears at
    seen: dict[tuple[str, str], dict] = {}
    for row in csv.DictReader(open(source)):
        for part in str(row["tissue_value"]).split(";"):
            for value in part.split("|"):
                value = value.strip()
                if not value or value.lower() == "nan":
                    continue
                key = (row["publication_id"], value)
                rec = seen.setdefault(
                    key, {"n": 0, "stages": collections.Counter(), "fields": set()}
                )
                rec["n"] += 1
                rec["stages"][row["development_stage_label"]] += 1
                rec["fields"].add(row["tissue_field"])

    with open(out_path, "w") as out:
        w = csv.writer(out, delimiter="\t", lineterminator="\n")
        w.writerow([
            "publication_id", "tissue_value", "n", "stages", "source_field",
            "expected_uberon_ids", "expected_label", "decision", "note",
        ])
        for (pub, value), rec in sorted(seen.items(), key=lambda kv: (-kv[1]["n"], kv[0])):
            m = mapping.get(value, {})
            ids = m.get("uberon_id", "")
            note = m.get("review", "")
            # A composite carries several ids; the mapping table keeps the full
            # list in its review column, so recover it rather than lose the rest.
            if note.startswith("composite -> "):
                ids = note.removeprefix("composite -> ").split(";")[0]
            w.writerow([
                pub, value, rec["n"],
                "; ".join(f"{s}:{c}" for s, c in sorted(rec["stages"].items())),
                "; ".join(sorted(rec["fields"])),
                ids, m.get("uberon_label", ""), m.get("match", ""), note,
            ])
    print(f"wrote {out_path}: {len(seen)} distinct (publication, tissue string) pairs")


if __name__ == "__main__":
    main()
