"""The package's JSON Schemas, and one way to check a document against them."""

from __future__ import annotations

import json
from functools import cache
from importlib import resources

import jsonschema

NAMES = ("conversion_spec", "manifest", "qc_report", "calibration", "scores", "region_profiles", "controls",
         "colocation_evidence", "region_census", "neighbour_matrix",
         "resources", "domain_profiles")


@cache
def load(name: str) -> dict:
    if name not in NAMES:
        raise KeyError(f"no schema {name!r}; have {', '.join(NAMES)}")
    return json.loads(resources.files(__package__).joinpath(f"{name}.schema.json").read_text())


def errors(name: str, document) -> list[str]:
    """Every schema violation in ``document``, as ``path: message`` lines; empty if valid."""
    validator = jsonschema.Draft202012Validator(load(name))
    out = []
    for err in sorted(validator.iter_errors(document), key=lambda e: list(e.absolute_path)):
        where = "/".join(str(p) for p in err.absolute_path) or "(top level)"
        out.append(f"{where}: {err.message}")
    return out
