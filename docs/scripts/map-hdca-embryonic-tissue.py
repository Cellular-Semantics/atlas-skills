# /// script
# requires-python = ">=3.11"
# dependencies = ["httpx"]
# ///
"""First-pass mapping of HDCA embryonic tissue strings to Uberon, annotated with
each term's existence bounds.

Deliberately conservative: exact match on label or exact synonym after
normalisation, plus pass-through of strings that already carry a CURIE. No fuzzy
matching, no embedding search, no LLM judgement -- so everything it returns is
checkable, and everything it misses is visibly missing rather than silently
wrong. Roughly 60% of occurrences map this way; closing the rest needs the
ontology-search route, not a better regex.

Bounds come from Ubergraph's `redundant` graph via check-definitional-floors,
so a term inherits the bounds of its superclasses.

Usage:  uv run docs/scripts/map-hdca-embryonic-tissue.py embryonic_tissue_fields.csv > mapping.tsv
"""

from __future__ import annotations

import collections
import csv
import re
import sys
from pathlib import Path
import importlib.util

_spec = importlib.util.spec_from_file_location(
    "floors", Path(__file__).parent / "check-definitional-floors.py"
)
floors = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(floors)

OBO = floors.OBO
RANK = floors.RANK

EMBRYONIC_STAGES = {
    "zygote stage", "cleavage stage", "2 cell stage", "4 cell stage", "8 cell stage",
    "blastula stage", "gastrula stage", "neurula stage", "organogenesis stage",
    "pharyngula stage", "late embryonic stage", "embryo stage",
}

# Strings that are not tissue at all. They reach the tissue column because the
# source files put several kinds of metadata in one place.
NOT_TISSUE = re.compile(
    r"^(missing|mix|mixture|whole sample|homo sapiens|nan|unknown|n/?a|other"
    r"|section \w+|sample ?\d*|\d+|cell line:.*|facs sorted.*"
    r"|primary tissue|donor ?\d*|male|female)$"
    # Several sources put stage, sex, age and condition in the tissue column.
    r"|^(sex|age|time|condition|stage|development(al)? stage(_\(days\))?)\s*:",
    re.I,
)
CURIE = re.compile(r"^(UBERON:\d{7})\b\s*(.*)$")
# Several sources prefix the value with its own field name.
FIELD_PREFIX = re.compile(
    r"^(tissue(/cell type)?|region|organ|anatomical ?site|source)\s*:\s*", re.I
)
# ...and several suffix it with the donor's age, which belongs in the stage
# column: "liver 6 week", "aorta-gonad-mesonephros 5.5 week".
AGE_SUFFIX = re.compile(r"\s+(at\s+)?(cs\s?\d+|\d+(\.\d+)?\s*(week|wk|pcw|day)s?)$", re.I)
# One publication writes a whole sentence describing the section. The anatomy in
# it is named after the full stop; everything before is the stage and plane.
SECTION_PROSE = re.compile(
    r"^transverse section of a human embryo[^.]*\.\s*", re.I
)
HUMAN_EMBRYONIC = re.compile(r"^human embryonic\s+", re.I)


def normalise(s: str) -> str:
    s = FIELD_PREFIX.sub("", s.strip())
    s = SECTION_PROSE.sub("", s)
    s = HUMAN_EMBRYONIC.sub("", s)
    s = AGE_SUFFIX.sub("", s).lower()
    s = re.sub(r"[_\-]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def load_aliases(path: Path) -> dict[str, tuple[str, str, str]]:
    """Hand-curated mappings for strings exact match cannot reach.

    Keyed on the normalised string so the same curation covers casing and the
    field-name prefixes. An empty id is a deliberate decision not to map, and
    the reason says why -- those are findings, not gaps.
    """
    out: dict[str, tuple[str, str, str]] = {}
    if not path.exists():
        return out
    for line in path.read_text().splitlines():
        if line.startswith("#") or not line.strip():
            continue
        parts = line.split("\t")
        if len(parts) < 2 or parts[0] == "tissue_value":
            continue
        out[normalise(parts[0])] = (
            parts[1],
            parts[2] if len(parts) > 2 else "",
            parts[3].strip() if len(parts) > 3 and parts[3].strip() else "high",
        )
    return out


def label_index() -> tuple[dict[str, str], dict[str, set[str]]]:
    rows = floors.query(f"""
        PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
        PREFIX oio: <http://www.geneontology.org/formats/oboInOwl#>
        SELECT ?s ?l ?syn WHERE {{
          ?s rdfs:label ?l .
          FILTER(STRSTARTS(STR(?s), "{OBO}UBERON_"))
          OPTIONAL {{ ?s oio:hasExactSynonym ?syn }}
        }}
    """)
    labels: dict[str, str] = {}
    index: dict[str, set[str]] = collections.defaultdict(set)
    for row in rows:
        term = row["s"]
        labels[term] = row["l"]
        index[normalise(row["l"])].add(term)
        if row.get("syn"):
            index[normalise(row["syn"])].add(term)
    return labels, index


def tissue_strings(path: str) -> collections.Counter:
    counts: collections.Counter = collections.Counter()
    for row in csv.DictReader(open(path)):
        for part in str(row["tissue_value"]).split(";"):
            for value in part.split("|"):
                value = value.strip()
                if value and value.lower() != "nan":
                    counts[value] += 1
    return counts


def main() -> None:
    source = sys.argv[1] if len(sys.argv) > 1 else "embryonic_tissue_fields.csv"
    labels, index = label_index()
    aliases = load_aliases(Path(__file__).parent.parent / "hdca-tissue-aliases.tsv")
    starts, _ = floors.start_bounds()
    ends, _ = floors.stage_bounds("RO_0002497", floors.REDUNDANT)
    end_rank = dict(RANK) | {"embryo stage": 11.5, "fully formed stage": 16.5}
    tight_start = {s: max(v, key=lambda o: RANK[o]) for s, v in starts.items()}
    tight_end = {s: min(v, key=lambda o: end_rank[o]) for s, v in ends.items()}

    print(
        "tissue_value\tn\tuberon_id\tuberon_label\tmatch\tconfidence"
        "\tstart_inferred\tend_inferred\ttransience\treview"
    )
    for value, n in tissue_strings(source).most_common():
        term, match, review, confidence = "", "", "", ""
        key = normalise(value)
        if NOT_TISSUE.match(key) or NOT_TISSUE.match(value.strip()):
            match = "not-a-tissue"
        elif key in aliases:
            curies, why, confidence = aliases[key]
            match = "curated" if curies else "no-term"
            review = why
            term = curies.split("|")[0].replace(":", "_") if curies else ""
            if "|" in curies:
                review = f"composite -> {curies}; {why}"
                confidence = "medium" if confidence == "high" else confidence
        elif (m := CURIE.match(value.strip())):
            term, match = m.group(1).replace(":", "_"), "pre-mapped"
        else:
            hits = index.get(normalise(value), set())
            if len(hits) == 1:
                term, match, confidence = next(iter(hits)), "exact", "high"
            elif hits:
                term, match, confidence = sorted(hits)[0], "ambiguous", "low"
                review = f"{len(hits)} terms share this label or synonym"
            else:
                match = "unmatched"

        start = tight_start.get(term, "") if term else ""
        end = tight_end.get(term, "") if term else ""
        if not term:
            transience = ""
        elif not end:
            transience = "unknown"
        elif end in EMBRYONIC_STAGES:
            transience = "closes-in-embryo"
        else:
            transience = "persists"
        # A bound of zygote stage is true of everything and tells you nothing.
        if start in ("zygote stage", "embryo stage") and not review:
            review = "start bound is vacuous"
        print(
            f"{value}\t{n}\t{term.replace('_', ':') if term else ''}\t"
            f"{labels.get(term, '')}\t{match}\t{confidence}\t{start}\t{end}"
            f"\t{transience}\t{review}"
        )


if __name__ == "__main__":
    main()
