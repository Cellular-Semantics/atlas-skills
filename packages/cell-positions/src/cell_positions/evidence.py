"""Check co-location evidence records against the results they cite.

A record is a claim, a relation, two types (or a type and a region), the
results of the tests, and a verdict. What can go wrong without the file
looking wrong: an accession typed from memory, a label that is the paper's
wording or a sibling type's name, a number rounded, perturbed or invented, a
category that is not the row's, a profile_id from another run, a verdict that
overstates what the categories give. Each is checked here against the results
file the record names. Whether the relation is the one the sentence asserts is
not checkable; that is the skill's judgement.
"""

from __future__ import annotations

import json
from pathlib import Path

from cell_positions import relations, schemas

#: Numbers are compared after rounding both to this many decimals (the CLI writes 3 to 5).
DECIMALS = 3


def _load(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def _rows(docs: list[dict]) -> list[dict]:
    out = []
    for d in docs:
        for r in d.get("rows", []):
            r = dict(r)
            r["_profile_id"] = d.get("profile_id")
            r["_kind"] = d.get("kind")
            out.append(r)
    return out


def _find(rows: list[dict], rec: dict, test) -> dict | None:
    a = rec["type_a"]["accession"]
    if test == "region":
        curie = (rec.get("region") or {}).get("curie")
        for r in rows:
            if r["_kind"] == "cell-positions region profiles" and r.get("type") == a and r.get("region") == curie:
                return r
        return None
    b = (rec.get("type_b") or {}).get("accession")
    for r in rows:
        if r["_kind"] == "cell-positions scores" and r.get("layer") == test and r.get("type_a") == a and r.get("type_b") == b:
            return r
    return None


def check(path: Path) -> list[str]:
    """Every problem in an evidence file, by record index; empty when it holds."""
    try:
        records = json.loads(path.read_text())
    except (OSError, ValueError) as exc:
        return [f"{path}: not readable JSON ({exc})"]
    errs = schemas.errors("colocation_evidence", records)
    if errs:
        return errs
    problems = []
    for i, rec in enumerate(records):
        where = f"record {i} ({rec['claim'][:60]!r})"
        docs, missing = [], []
        for f in rec["results_file"]:
            p = Path(f) if Path(f).is_absolute() else path.parent / f
            d = _load(p) or _load(Path(f))
            (docs.append(d) if d else missing.append(f))
        if missing:
            problems.append(f"{where}: results file(s) {missing} not found or not JSON; every number must trace to one")
            continue
        for d in docs:
            if d.get("profile_id") != rec["profile_id"]:
                problems.append(f"{where}: profile_id {rec['profile_id']} but {d.get('kind')} has {d.get('profile_id')}")
            if d.get("dataset_id") != rec["dataset_id"] or d.get("level") != rec["level"]:
                problems.append(f"{where}: dataset/level {rec['dataset_id']}/{rec['level']} but results are "
                                f"{d.get('dataset_id')}/{d.get('level')}")
        rows = _rows(docs)
        if rec["relation"] == "confined_to_region":
            if not rec.get("region"):
                problems.append(f"{where}: confined_to_region needs a region")
        elif not rec.get("type_b"):
            problems.append(f"{where}: relation {rec['relation']} needs type_b")
        results = {}
        row_scales = []
        for t in rec["tests"]:
            row = _find(rows, rec, t["test"])
            if row is None:
                problems.append(f"{where}: no {('layer ' + str(t['test'])) if t['test'] != 'region' else 'region'} "
                                "row for these types in the results file: the result was not computed, or the "
                                "accessions are not the ones scored")
                continue
            # ID-label agreement, against the labels the scoring took from the taxonomy.
            if t["test"] == "region":
                if rec["type_a"]["label"] != row.get("label"):
                    problems.append(f"{where}: type_a label {rec['type_a']['label']!r} is not the taxonomy's "
                                    f"{row.get('label')!r} for {rec['type_a']['accession']}")
                acronym = rec["region"].get("acronym")
                if acronym is not None and acronym != row.get("region_acronym"):
                    problems.append(f"{where}: region acronym {acronym!r} is not the CCF's "
                                    f"{row.get('region_acronym')!r} for {rec['region']['curie']}")
            else:
                for side in ("a", "b"):
                    lab = rec[f"type_{side}"]["label"]
                    if lab != row.get(f"label_{side}"):
                        problems.append(f"{where}: type_{side} label {lab!r} is not the taxonomy's "
                                        f"{row.get(f'label_{side}')!r} for {row.get(f'type_{side}')}")
            actual = row.get("verdict") if t["test"] == "region" else row.get("category")
            if t["result"] != actual:
                problems.append(f"{where}: test {t['test']} result {t['result']!r} but the row says {actual!r}")
            if t["test"] != "region":
                # scale_um is optional on a test; when given it must be the row's.
                if "scale_um" in t and t["scale_um"] != row.get("scale_um"):
                    problems.append(f"{where}: test {t['test']} scale_um {t['scale_um']} but the row says "
                                    f"{row.get('scale_um')}")
                if row.get("scale_um") is not None:
                    row_scales.append(row["scale_um"])
            for k, v in (t.get("numbers") or {}).items():
                if k not in row:
                    problems.append(f"{where}: number {k!r} is not a field of the row; numbers must be copied by name")
                elif not _same(v, row[k]):
                    problems.append(f"{where}: {k} = {v} but the row says {row[k]}")
            results[t["test"]] = actual
        expected = relations.verdict(rec["relation"], results)
        if rec["verdict"] != expected:
            problems.append(f"{where}: verdict {rec['verdict']!r}, but relation {rec['relation']!r} with "
                            f"{results} gives {expected!r}")
        # The record's scale is the coarsest of its tests' scales, taken from the
        # rows: finer overstates the result, coarser misreports it.
        if row_scales and rec.get("scale_um") is not None and rec["scale_um"] != max(row_scales):
            coarsest = max(row_scales)
            how = "finer than" if rec["scale_um"] < coarsest else "not"
            problems.append(f"{where}: scale_um {rec['scale_um']} is {how} the coarsest test scale ({coarsest}); "
                            "the record's scale must be its coarsest test's")
    return problems


def _same(a, b) -> bool:
    if a is None or b is None:
        return a is b
    if isinstance(b, list):
        return False
    try:
        return round(float(a), DECIMALS) == round(float(b), DECIMALS)
    except (TypeError, ValueError):
        return a == b
