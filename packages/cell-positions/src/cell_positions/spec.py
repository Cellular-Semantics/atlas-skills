"""Conversion specs: load, check against the schema, then the rules a schema cannot say."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from cell_positions import schemas

#: obs columns the conversion writes itself; extra_obs may not reuse them.
RESERVED_OBS = {"cell_set_accession", "specimen_id", "section_id", "section_z_um",
                "parcellation_index", "confidence", "instance_id", "has_ccf"}


class SpecError(ValueError):
    """The spec is malformed, inconsistent, or still has unresolved assumptions."""

    def __init__(self, problems: list[str]):
        self.problems = problems
        super().__init__("; ".join(problems))


def primary_source(spec: dict) -> str:
    names = [k for k, v in spec["sources"].items() if "join_on" not in v]
    if len(names) != 1:
        raise SpecError([f"sources: exactly one source must have no join_on (the primary); found {names or 'none'}"])
    return names[0]


def needed_columns(spec: dict) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    """Per source: every column the spec names, and those to read as strings."""
    cols: dict[str, set[str]] = {s: set() for s in spec["sources"]}
    text: dict[str, set[str]] = {s: set() for s in spec["sources"]}

    def add(src, col, as_text=False):
        cols[src].add(col)
        if as_text:
            text[src].add(col)

    for name, s in spec["sources"].items():
        if "join_on" in s:
            add(name, s["join_on"]["column"], True)
            add(primary_source(spec), s["join_on"]["primary_column"], True)
    for key in ("cell_id", "specimen_id", "section_id"):
        add(spec[key]["source"], spec[key]["column"], True)
    add(spec["spatial"]["source"], spec["spatial"]["columns"][0])
    add(spec["spatial"]["source"], spec["spatial"]["columns"][1])
    if "section_z" in spec:
        add(spec["section_z"]["source"], spec["section_z"]["column"])
    if "spatial_ccf" in spec:
        for c in spec["spatial_ccf"]["columns"]:
            add(spec["spatial_ccf"]["source"], c)
    for key in ("parcellation_index", "confidence"):
        if key in spec:
            add(spec[key]["source"], spec[key]["column"])
    acc = spec["accession"]
    add(acc["source"], acc["column"], True)
    if "cross_check" in acc:
        add(acc["source"], acc["cross_check"]["column"], True)
    for e in spec.get("extra_obs", []):
        add(e["source"], e["column"])
    # As text: a string filter value ('0423') must meet the column as written,
    # not as a parsed number; numeric filters parse it back.
    for f in spec.get("filters", []):
        add(f["source"], f["column"], True)
    return cols, text


def column_problems(spec: dict, data_root: Path) -> tuple[list[str], list[str]]:
    """``(problems, unchecked)``: columns the spec names that its source files do not have.

    A source not on disk is listed as unchecked, not as a problem.
    """
    import pandas as pd

    cols, _ = needed_columns(spec)
    found, unchecked = [], []
    for name, s in spec["sources"].items():
        path = data_root / s["path"]
        if not path.exists():
            unchecked.append(f"source {name!r}: {path} not on disk, columns unchecked")
            continue
        header = set(pd.read_csv(path, nrows=0).columns)
        for col in sorted(cols[name] - header):
            found.append(f"source {name!r} has no column {col!r} (header: {sorted(header)})")
    return found, unchecked


def problems(spec: dict, allow_unresolved: bool = False) -> list[str]:
    """Schema errors, then semantic ones. Empty means the spec can be run.

    ``allow_unresolved`` leaves open assumptions out (see ``unresolved``).
    """
    errs = schemas.errors("conversion_spec", spec)
    if errs:
        return errs
    out: list[str] = []
    sources = spec["sources"]
    primaries = [k for k, v in sources.items() if "join_on" not in v]
    if len(primaries) != 1:
        out.append(f"sources: exactly one source must have no join_on; found {primaries or 'none'}")
    primary = primaries[0] if len(primaries) == 1 else None

    def ref(where: str, src: str):
        if src not in sources:
            out.append(f"{where}: source {src!r} is not in sources ({', '.join(sources)})")

    for key in ("cell_id", "specimen_id", "section_id", "spatial", "section_z", "spatial_ccf",
                "parcellation_index", "confidence", "accession"):
        if key in spec:
            ref(key, spec[key]["source"])
    for i, e in enumerate(spec.get("extra_obs", [])):
        ref(f"extra_obs/{i}", e["source"])
        if e["name"] in RESERVED_OBS:
            out.append(f"extra_obs/{i}: name {e['name']!r} is a standard obs column")
    if primary and spec["cell_id"]["source"] != primary:
        out.append(f"cell_id: must come from the primary source {primary!r}")
    if "spatial_ccf" in spec and "ccf" not in spec:
        out.append("ccf: required when spatial_ccf is given (bounds and parcellation checks need the volume)")
    if "parcellation_index" in spec and "spatial_ccf" not in spec:
        out.append("parcellation_index: given without spatial_ccf; the validator cannot check it")

    acc = spec["accession"]
    type_cols = {acc["column"], *spec.get("type_columns", [])}
    if "cross_check" in acc:
        type_cols.add(acc["cross_check"]["column"])
        if acc["cross_check"]["method"] == acc["method"] and acc["cross_check"]["column"] == acc["column"]:
            out.append("accession/cross_check: the same route as the main mapping checks nothing")
    for i, f in enumerate(spec.get("filters", [])):
        ref(f"filters/{i}", f["source"])
        # notna on a label column drops unlabelled cells, which belong to no type.
        if f["column"] in type_cols and f["op"] != "notna":
            out.append(f"filters/{i}: filters on cell-type column {f['column']!r} are refused; "
                       "every filter must apply to all types alike")
        if f["op"] != "notna" and "value" not in f:
            out.append(f"filters/{i}: op {f['op']!r} needs a value")
    if not allow_unresolved:
        out += unresolved(spec)
    return out


def unresolved(spec: dict) -> list[str]:
    """The open assumptions. They block convert, but are a legitimate state for a
    spec to be saved in while the user is asked."""
    return [f"assumptions/{i} ({a['about']}) is unresolved: {a['statement']} "
            "Settle it (inspect, documentation, or ask the user) before converting."
            for i, a in enumerate(spec.get("assumptions", [])) if a.get("status") == "unresolved"]


def load(path: Path | str) -> tuple[dict, str]:
    """``(spec, sha256 of the file)``. Raises SpecError listing every problem."""
    raw = Path(path).read_bytes()
    try:
        spec = json.loads(raw)
    except ValueError as exc:
        raise SpecError([f"not JSON: {exc}"]) from exc
    found = problems(spec)
    if found:
        raise SpecError(found)
    return spec, hashlib.sha256(raw).hexdigest()
