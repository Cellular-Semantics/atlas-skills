"""The committed gold: cases, tiers, provenance and the pinned file listings."""

from __future__ import annotations

import json
from importlib import resources

PACKAGE = "dataset_retrieval_eval"
SETS = ("retrieval",)


def _read(set_name: str, name: str) -> str:
    if set_name not in SETS:
        raise ValueError(f"unknown set {set_name!r}; choose from {', '.join(SETS)}")
    return resources.files(PACKAGE).joinpath(f"data/{set_name}/{name}").read_text(encoding="utf-8")


def source(set_name: str) -> dict:
    return json.loads(_read(set_name, "SOURCE.json"))


def cases(set_name: str) -> dict[str, dict]:
    """Every case in a set, keyed by id."""
    out = {}
    for line in _read(set_name, "cases.jsonl").splitlines():
        if line.strip():
            case = json.loads(line)
            out[case["id"]] = case
    return out


def tiers(set_name: str) -> dict[str, dict]:
    """``{tier: {ids, note}}``."""
    return json.loads(_read(set_name, "tiers.json"))


def tier_cases(set_name: str, tier: str) -> dict[str, dict]:
    everything = cases(set_name)
    return {i: everything[i] for i in tiers(set_name)[tier]["ids"]}


def listing(set_name: str, case: dict) -> dict:
    """The pinned ``dataset-retrieval list-files`` output for a case's accession."""
    return json.loads(_read(set_name, f"listings/{case['listing']}"))


def listed_files(set_name: str, case: dict) -> dict[str, dict]:
    """``{name: file entry}`` of a case's pinned listing."""
    return {f["name"]: f for f in listing(set_name, case)["files"]}
