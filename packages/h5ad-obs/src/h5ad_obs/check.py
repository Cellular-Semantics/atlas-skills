"""Check an obs table or a profile after the fact: `h5ad-obs --check FILE`.

`h5ad-obs` checks its own JSON before printing it (schema.py). This checks a
*file*: one the CLI wrote, or one an agent derived from it afterwards, which is
where things go wrong. A subset written with `to_csv(index=False)` loses the
cell ids, `reset_index()` renames them `index`, a concatenation repeats them,
and a profile edited by hand stops adding up. Each reads perfectly well and is
wrong.

Two kinds of file, told apart by suffix:

- **obs table** (`.parquet`, `.csv`, `.tsv`): the floor the README promises.
  The cell ids are there under `cell_id` (the index, or a column), unique and
  never null, and the table has rows. A `.tsv` is tab-separated and a `.csv`
  comma-separated.
- **profile** (`.json`): `profile.schema.json`, then whether it adds up:
  `n_columns` is the number of columns, names are unique, nothing was scanned
  that is not there, an exact count is not larger than what it counts, a
  constant column has at most one value, an estimate is flagged as one, and a
  numeric range is ordered.

What it cannot see: whether the values are the file's own. A relabelled cell
type, a renamed column, a dropped row or an edited sample value all leave a
well-formed file. Only a read of the source can say, and that is not this.

Every problem has a stable code, so a test (and the catch-rate measurement)
can tell which rule fired.
"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from .reader import INDEX_NAME
from .schema import validate

TABLE_SUFFIXES = {".parquet": None, ".csv": ",", ".tsv": "\t"}


def _problem(code: str, message: str) -> dict:
    return {"code": code, "message": message}


def kind_of(path: Path) -> str | None:
    suffix = path.suffix.lower()
    if suffix in TABLE_SUFFIXES:
        return "obs-table"
    if suffix == ".json":
        return "profile"
    return None


# --- obs tables -----------------------------------------------------------------

def _read_table(path: Path) -> tuple[pd.DataFrame | None, list[dict]]:
    suffix = path.suffix.lower()
    if suffix == ".parquet":
        try:
            df = pd.read_parquet(path)
        except Exception as exc:  # any unreadable file is one problem
            return None, [_problem("unreadable", f"not a readable parquet file ({exc})")]
        if df.index.name == INDEX_NAME:
            df = df.reset_index()
        return df, []

    sep = TABLE_SUFFIXES[suffix]
    try:
        with path.open(encoding="utf-8", errors="replace") as fh:
            header = fh.readline().rstrip("\r\n")
    except OSError as exc:
        return None, [_problem("unreadable", f"cannot read the file ({exc})")]
    if not header:
        return None, [_problem("empty_table", "the file is empty: no header, no rows")]
    other = "," if sep == "\t" else "\t"
    if sep not in header and other in header:
        want, got = ("tab", "comma") if sep == "\t" else ("comma", "tab")
        return None, [_problem(
            "wrong_separator",
            f"a {suffix} file must be {want}-separated, but its header is "
            f"{got}-separated. Write it again with sep={sep!r}.")]
    try:
        df = pd.read_csv(path, sep=sep, dtype=str, keep_default_na=False,
                         na_values=[""], low_memory=False)
    except Exception as exc:
        return None, [_problem("unreadable", f"not a readable {suffix} file ({exc})")]
    return df, []


def check_table(path: Path) -> list[dict]:
    df, problems = _read_table(path)
    if df is None:
        return problems
    if len(df) == 0:
        problems.append(_problem("empty_table", "the table has a header but no rows"))
    if INDEX_NAME not in df.columns:
        first = str(df.columns[0]) if len(df.columns) else "(none)"
        hint = ""
        if first in ("index", "Unnamed: 0", "", "level_0") or first.lower() in (
                "cell", "cells", "barcode", "barcodes", "cellid", "cell_ids", "obs_names"):
            hint = (f" The first column is `{first}`: if it holds the cell ids, "
                    f"name it `{INDEX_NAME}`.")
        problems.append(_problem(
            "missing_cell_id",
            f"no `{INDEX_NAME}`: the cell ids are lost, so rows cannot be joined back "
            f"to cells. Keep the index when writing (pandas: `index=True`, the "
            f"default; not `reset_index(drop=True)` or `index=False`).{hint}"))
        return problems
    ids = df[INDEX_NAME]
    n_null = int(ids.isna().sum())
    if n_null:
        problems.append(_problem("null_cell_id", f"{n_null} row(s) have no `{INDEX_NAME}`"))
    dupes = ids[ids.duplicated(keep=False) & ids.notna()]
    if len(dupes):
        example = str(dupes.iloc[0])
        problems.append(_problem(
            "duplicate_cell_id",
            f"{dupes.nunique()} `{INDEX_NAME}` value(s) repeat, e.g. `{example}`: a "
            "cell appears more than once (a concatenation or a merge?)"))
    return problems


# --- profiles -------------------------------------------------------------------

def check_profile_obj(prof) -> list[dict]:
    if not isinstance(prof, dict):
        return [_problem("not_a_profile", "the file is JSON but not an object")]
    problems = [_problem("schema", p) for p in validate(prof, "profile")]
    columns = prof.get("columns")
    if not isinstance(columns, list):
        return problems
    columns = [c for c in columns if isinstance(c, dict)]
    n_rows, n_scanned = prof.get("n_rows"), prof.get("n_scanned")
    ints = isinstance(n_rows, int) and isinstance(n_scanned, int)

    if isinstance(prof.get("n_columns"), int) and prof["n_columns"] != len(columns):
        problems.append(_problem(
            "n_columns_mismatch",
            f"n_columns is {prof['n_columns']} but {len(columns)} columns are listed"))
    names = [c.get("name") for c in columns]
    seen, repeated = set(), []
    for n in names:
        if n in seen and n not in repeated:
            repeated.append(n)
        seen.add(n)
    if repeated:
        problems.append(_problem("duplicate_column",
                                 f"column(s) listed twice: {', '.join(map(str, repeated))}"))
    if ints and n_scanned > n_rows:
        problems.append(_problem("scanned_exceeds_rows",
                                 f"n_scanned ({n_scanned}) is more than n_rows ({n_rows})"))

    for c in columns:
        name, nu = c.get("name"), c.get("n_unique")
        if not isinstance(nu, int):
            continue
        exact = c.get("n_unique_estimated") is False
        if c.get("kind") == "categorical" and isinstance(c.get("n_categories"), int):
            if nu != c["n_categories"]:
                problems.append(_problem(
                    "unique_count_mismatch",
                    f"`{name}`: a categorical's n_unique is its category count "
                    f"({c['n_categories']}), not {nu}"))
        elif ints and exact and nu > n_rows:
            problems.append(_problem(
                "unique_exceeds_rows",
                f"`{name}`: n_unique ({nu}) is more than n_rows ({n_rows})"))
        elif ints and not exact and nu > n_scanned:
            problems.append(_problem(
                "unique_exceeds_scan",
                f"`{name}`: n_unique ({nu}) is more than the {n_scanned} rows scanned"))
        if (ints and c.get("kind") in ("string", "array", "nullable")
                and isinstance(c.get("n_unique_estimated"), bool)
                and c["n_unique_estimated"] != (n_scanned < n_rows)):
            problems.append(_problem(
                "estimate_flag_wrong",
                f"`{name}`: n_unique_estimated is {c['n_unique_estimated']}, but "
                f"{n_scanned} of {n_rows} rows were scanned"))
        if c.get("constant") is True and (nu > 1 or c.get("n_unique_estimated") is True):
            problems.append(_problem(
                "constant_contradiction",
                f"`{name}`: marked constant, but n_unique is {nu}"
                + (" and only an estimate" if c.get("n_unique_estimated") else "")))
        num = c.get("numeric")
        if (isinstance(num, dict)
                and all(isinstance(num.get(k), (int, float)) for k in ("min", "max", "median"))
                and not num["min"] <= num["median"] <= num["max"]):
            problems.append(_problem(
                "numeric_range_disordered",
                f"`{name}`: numeric min {num['min']}, median {num['median']}, "
                f"max {num['max']} are not in order"))
    return problems


def check_profile(path: Path) -> list[dict]:
    try:
        prof = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as exc:
        return [_problem("unreadable", f"cannot read the file ({exc})")]
    except json.JSONDecodeError as exc:
        return [_problem("not_json", f"not valid JSON ({exc})")]
    return check_profile_obj(prof)


def check_file(path: str | Path) -> dict:
    """The verdict on one file, shaped as `check.schema.json`."""
    path = Path(path)
    kind = kind_of(path)
    if kind is None:
        problems = [_problem("unknown_kind",
                             "expected an obs table (.parquet, .csv, .tsv) or a profile (.json)")]
    elif not path.is_file():
        problems = [_problem("missing_file", "no such file")]
    elif kind == "obs-table":
        problems = check_table(path)
    else:
        problems = check_profile(path)
    return {"path": str(path), "kind": kind, "ok": not problems, "problems": problems}
