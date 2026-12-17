#!/usr/bin/env python3
"""How much of what goes wrong in a written obs table or profile does `h5ad-obs --check` catch?

    python3 evals/remote-h5ad-obs/obs_catch_rate.py          # the table, as markdown
    python3 evals/remote-h5ad-obs/obs_catch_rate.py --json

Offline, deterministic and free. Needs `h5ad-obs[parquet]` installed (CI's main
venv, or `packages/h5ad-obs/.venv`).

The bases are real in shape and synthetic in data. Each comes from one of the
committed CELLxGENE obs profiles (`evals/author-annotation-columns/fixtures/
profiles/`): its real column names, filled with that column's own sample values,
indexed by cell ids, and written the way `h5ad-obs` writes them (parquet, csv,
tsv). Profiles of those frames, plus the package's committed format-1 profile,
are the profile bases. Each mutation class is one specific way a file goes
wrong, applied to every base it fits, one at a time. A class counts as caught
when the check reports the code that class is about, so a mutation caught for
another reason does not count.

- **catchable** classes must be caught every time;
- **controls** are changes that are fine (a row or column subset, reordered
  columns, an added column, the ids as a plain `cell_id` column, a reindented
  profile, a profile of fewer columns) and must never be flagged;
- **not catchable** classes are what a file check cannot see: a relabelled
  value, a renamed column, an edited sample or count that still adds up. They
  are measured so the limit is stated, not hidden; the expected rate is 0. Only
  a read of the source could catch them.

The rates measure the check against these mutations. They do not say how often
an agent makes each mistake.
"""
from __future__ import annotations

import argparse
import ast
import copy
import json
import sys
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from h5ad_obs import profile_frame
from h5ad_obs.check import check_file, check_profile_obj

ROOT = Path(__file__).resolve().parents[2]
PROFILES = ROOT / "evals" / "author-annotation-columns" / "fixtures" / "profiles"
FORMAT_1 = ROOT / "packages" / "h5ad-obs" / "tests" / "fixtures" / "profile_format_1.json"

#: Ten committed profiles, chosen by id so the base set never moves: small and
#: large obs, few and many columns, Patch-seq and atlas-style naming.
BASE_IDS = [
    "e48806af-87d1-45ae-843a-c7ee06eac672",  # Tasic 2016, 37 columns
    "070d3916-633e-43af-bcc6-30358a327161",  # 145 columns
    "1dbc9400-aeb1-44b4-ba4a-a738c368570f",
    "0054013c-290b-437e-b98e-642aa77d6ebc",
    "01a9a94d-b038-4b67-9658-de77e072f1a9",
    "01afd5b8-21be-4869-a686-1fe94ff6f4d8",
    "01bc7039-961f-4c24-b407-d535a2a7ba2c",
    "06a7ffec-2697-4d6f-96f6-d00a34bedb3d",
    "0bb62fec-0cf1-46e1-9d10-de65a6d4f814",
    "1cbe52c1-0567-4188-9c18-9d7271c56055",
]
N_ROWS = 120


def frame_from_profile(path: Path) -> pd.DataFrame:
    """The profile's real columns, each filled by cycling its own sample values."""
    cols: dict[str, list] = {}
    for line in path.read_text().splitlines()[4:]:
        parts = line.split(" | ")
        if len(parts) != 5:
            continue
        name, kind, _nu, _meas, sample = parts
        sample = sample.removesuffix(", ...")
        try:
            values = ast.literal_eval(f"[{sample}]")
        except (ValueError, SyntaxError):
            continue
        if not values or name in cols:
            continue
        values = [v for _, v in zip(range(N_ROWS), _cycle(values), strict=False)]
        cols[name] = (pd.Categorical(values) if kind.startswith("categorical")
                      and all(isinstance(v, str) for v in values) else values)
    df = pd.DataFrame(cols)
    df.index = pd.Index([f"{path.stem[:8]}-c{i:04d}" for i in range(len(df))], name="cell_id")
    return df


def _cycle(values):
    while True:
        yield from values


def write(df: pd.DataFrame, path: Path, **kw) -> None:
    """As `h5ad-obs` writes: the index kept, unless a mutation says otherwise."""
    if path.suffix == ".parquet":
        df.to_parquet(path, **{k: v for k, v in kw.items() if k == "index"})
    else:
        df.to_csv(path, sep=kw.pop("sep", "\t" if path.suffix == ".tsv" else ","), **kw)


# --- table mutations ---------------------------------------------------------------
# Each takes (frame, path) and writes the mutated file, or returns False if it
# does not apply to this base.

TableMutation = Callable[[pd.DataFrame, Path], bool]


def t_drop_index(df, path):
    write(df, path, index=False) if path.suffix != ".parquet" else \
        df.reset_index(drop=True).to_parquet(path)
    return True


def t_index_renamed(df, path):
    out = df.copy()
    out.index.name = None
    write(out.reset_index(), path, index=False) if path.suffix != ".parquet" else \
        out.reset_index().to_parquet(path)
    return True


def t_duplicate_rows(df, path):
    write(pd.concat([df, df.head(5)]), path)
    return True


def t_null_id(df, path):
    out = df.copy()
    ids = list(out.index)
    ids[3] = None
    out.index = pd.Index(ids, name="cell_id")
    write(out, path)
    return True


def t_empty(df, path):
    write(df.head(0), path)
    return True


def t_wrong_separator(df, path):
    if path.suffix == ".parquet":
        return False
    write(df, path, sep="," if path.suffix == ".tsv" else "\t")
    return True


# controls
def c_row_subset(df, path):
    write(df.iloc[::3], path)
    return True


def c_column_subset(df, path):
    write(df[df.columns[: max(1, len(df.columns) // 2)]], path)
    return True


def c_reordered_columns(df, path):
    write(df[list(reversed(df.columns))], path)
    return True


def c_added_column(df, path):
    write(df.assign(note="checked"), path)
    return True


def c_ids_as_column(df, path):
    write(df.reset_index(), path, index=False) if path.suffix != ".parquet" else \
        df.reset_index().to_parquet(path)
    return True


def c_reordered_rows(df, path):
    write(df.iloc[::-1], path)
    return True


# not catchable
def n_relabelled(df, path):
    out = df.copy()
    col = next((c for c in out.columns if isinstance(out[c].dtype, pd.CategoricalDtype)), None)
    if col is None:
        return False
    cats = list(out[col].cat.categories)
    if len(cats) < 2:
        return False
    out[col] = out[col].cat.rename_categories(cats[1:] + cats[:1])
    write(out, path)
    return True


def n_renamed_column(df, path):
    write(df.rename(columns={df.columns[0]: f"{df.columns[0]}_renamed"}), path)
    return True


@dataclass
class Klass:
    name: str
    group: str            # catchable | control | not catchable
    code: str | None      # the code that counts as a catch
    fn: Callable


TABLE_CLASSES = [
    Klass("index dropped on write", "catchable", "missing_cell_id", t_drop_index),
    Klass("index renamed by reset_index()", "catchable", "missing_cell_id", t_index_renamed),
    Klass("rows repeated (concatenation)", "catchable", "duplicate_cell_id", t_duplicate_rows),
    Klass("a cell id lost", "catchable", "null_cell_id", t_null_id),
    Klass("header and no rows", "catchable", "empty_table", t_empty),
    Klass("separator not the suffix's", "catchable", "wrong_separator", t_wrong_separator),
    Klass("a row subset", "control", None, c_row_subset),
    Klass("a column subset", "control", None, c_column_subset),
    Klass("columns reordered", "control", None, c_reordered_columns),
    Klass("a column added", "control", None, c_added_column),
    Klass("ids as a plain `cell_id` column", "control", None, c_ids_as_column),
    Klass("rows reordered", "control", None, c_reordered_rows),
    Klass("values relabelled", "not catchable", None, n_relabelled),
    Klass("a column renamed", "not catchable", None, n_renamed_column),
]


# --- profile mutations -----------------------------------------------------------------
# Each takes a profile dict and returns the mutated copy, or None if it does not apply.

def _first(p, pred):
    return next((c for c in p["columns"] if pred(c)), None)


def _mut(fn):
    def apply(p):
        q = copy.deepcopy(p)
        return q if fn(q) is not False else None
    return apply


def _set(col, **kw):
    if col is None:
        return False
    col.update(kw)
    return True




def _flip_estimate(p):
    col = _first(p, lambda c: c["kind"] in ("string", "array", "nullable")
                 and isinstance(c["n_unique_estimated"], bool))
    if col is None:
        return False
    col["n_unique_estimated"] = not col["n_unique_estimated"]
    # Keep the count consistent with the new claim, so only the flag is wrong.
    if col["n_unique_estimated"] is False and col["n_unique"] > p["n_rows"]:
        return False
    if col["n_unique_estimated"] is True and col["n_unique"] > p["n_scanned"]:
        return False
    return not (col["constant"] and col["n_unique_estimated"])


def _disorder(p):
    col = _first(p, lambda c: c["numeric"] is not None
                 and c["numeric"]["max"] > c["numeric"]["min"])
    if col is None:
        return False
    num = col["numeric"]
    num["min"], num["max"] = num["max"], num["min"]
    return True


PROFILE_CLASSES = [
    Klass("format dropped", "catchable", "schema", _mut(lambda p: p.pop("profile_format"))),
    Klass("another format", "catchable", "schema", _mut(lambda p: p.update(profile_format=2))),
    Klass("a field added", "catchable", "schema",
          _mut(lambda p: p["columns"][0].update(note="edited"))),
    Klass("byte accounting on a local profile", "catchable", "schema",
          _mut(lambda p: p.update(range_requests=3) if p["source_kind"] == "local-table"
               else False)),
    Klass("n_columns off by one", "catchable", "n_columns_mismatch",
          _mut(lambda p: p.update(n_columns=p["n_columns"] + 1))),
    Klass("a column listed twice", "catchable", "duplicate_column",
          _mut(lambda p: (p["columns"].append(copy.deepcopy(p["columns"][0])),
                          p.update(n_columns=len(p["columns"]))))),
    Klass("more scanned than rows", "catchable", "scanned_exceeds_rows",
          _mut(lambda p: p.update(n_scanned=p["n_rows"] + 1))),
    Klass("a categorical's count edited", "catchable", "unique_count_mismatch",
          _mut(lambda p: _set(_first(p, lambda c: c["kind"] == "categorical"),
                              n_unique=10_000))),
    Klass("an exact count above the rows", "catchable", "unique_exceeds_rows",
          _mut(lambda p: _set(_first(p, lambda c: c["kind"] != "categorical"
                                     and c["n_unique_estimated"] is False),
                              n_unique=p["n_rows"] + 1))),
    Klass("an estimate above the scan", "catchable", "unique_exceeds_scan",
          _mut(lambda p: _set(_first(p, lambda c: c["kind"] != "categorical"
                                     and c["n_unique_estimated"] is True),
                              n_unique=p["n_scanned"] + 1))),
    Klass("an estimate passed off as exact", "catchable", "estimate_flag_wrong",
          _mut(_flip_estimate)),
    Klass("constant claimed with many values", "catchable", "constant_contradiction",
          _mut(lambda p: _set(_first(p, lambda c: isinstance(c["n_unique"], int)
                                     and c["n_unique"] > 1), constant=True))),
    Klass("a numeric range out of order", "catchable", "numeric_range_disordered",
          _mut(_disorder)),
    Klass("keys reordered", "control", None,
          _mut(lambda p: [p.update({k: p.pop(k)}) for k in list(p)[::-1]])),
    Klass("a profile of fewer columns", "control", None,
          _mut(lambda p: (p.update(columns=p["columns"][1:]),
                          p.update(n_columns=len(p["columns"]))) if len(p["columns"]) > 1
               else False)),
    Klass("a sample value edited", "not catchable", None,
          _mut(lambda p: _set(_first(p, lambda c: c["sample"]), sample=["edited"]))),
    Klass("a column renamed", "not catchable", None,
          _mut(lambda p: p["columns"][0].update(name=p["columns"][0]["name"] + "_x"))),
    Klass("an exact count edited within range", "not catchable", None,
          _mut(lambda p: _set(_first(p, lambda c: c["kind"] != "categorical"
                                     and c["n_unique_estimated"] is False
                                     and isinstance(c["n_unique"], int) and c["n_unique"] > 2
                                     and not c["constant"]),
                              n_unique=2))),
]


# --- running -----------------------------------------------------------------------------

def table_bases() -> list[tuple[str, pd.DataFrame]]:
    return [(i[:8], frame_from_profile(PROFILES / f"{i}.txt")) for i in BASE_IDS]


def profile_bases() -> list[tuple[str, dict]]:
    out = []
    for label, df in table_bases():
        out.append((label, json.loads(json.dumps(profile_frame(df, source=label),
                                                  default=str))))
    # Big enough that the scan is partial, so the estimate rules have something to bite.
    rng = np.random.default_rng(0)
    big = pd.DataFrame({"score": rng.random(3000), "donor": [f"d{i % 7}" for i in range(3000)],
                        "barcode": [f"b{i}" for i in range(3000)]})
    out.append(("partial-scan", json.loads(json.dumps(profile_frame(big, source="big"),
                                                      default=str))))
    out.append(("format-1 fixture", json.loads(FORMAT_1.read_text())))
    return out


def measure() -> dict:
    results = {}
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        bases = table_bases()
        # Every base must pass unmutated, or a "catch" could be a fault already there.
        for label, df in bases:
            for fmt in ("parquet", "csv", "tsv"):
                path = tmp / f"{label}_obs.{fmt}"
                write(df, path)
                verdict = check_file(path)
                assert verdict["ok"], (label, fmt, verdict)
        for k in TABLE_CLASSES:
            n = caught = flagged = 0
            for label, df in bases:
                for fmt in ("parquet", "csv", "tsv"):
                    path = tmp / f"{label}_{k.fn.__name__}_obs.{fmt}"
                    if not k.fn(df, path):
                        continue
                    codes = [p["code"] for p in check_file(path)["problems"]]
                    n += 1
                    flagged += bool(codes)
                    caught += bool(k.code and k.code in codes)
            results[("obs table", k.name)] = _row(k, n, caught, flagged)

    pbases = profile_bases()
    for label, prof in pbases:
        assert check_profile_obj(prof) == [], (label, check_profile_obj(prof))
    for k in PROFILE_CLASSES:
        n = caught = flagged = 0
        for _label, prof in pbases:
            mutated = k.fn(prof)
            if mutated is None:
                continue
            codes = [p["code"] for p in check_profile_obj(mutated)]
            n += 1
            flagged += bool(codes)
            caught += bool(k.code and k.code in codes)
        results[("profile", k.name)] = _row(k, n, caught, flagged)
    return {"n_table_bases": len(table_bases()) * 3, "n_profile_bases": len(pbases),
            "classes": [{"file": f, "class": c, **r} for (f, c), r in results.items()]}


def _row(k: Klass, n: int, caught: int, flagged: int) -> dict:
    rate = (caught if k.group == "catchable" else flagged) / n if n else None
    return {"group": k.group, "code": k.code, "n": n, "caught": caught,
            "flagged": flagged, "rate": rate}


def as_markdown(m: dict) -> str:
    lines = [f"Bases: {m['n_table_bases']} obs tables (10 committed profiles x 3 formats), "
             f"{m['n_profile_bases']} profiles.", "",
             "| file | class | group | n | rate | code |", "|---|---|---|---|---|---|"]
    for r in m["classes"]:
        what = "caught" if r["group"] == "catchable" else "flagged"
        rate = "n/a" if r["rate"] is None else f"{r['rate']:.0%} {what}"
        lines.append(f"| {r['file']} | {r['class']} | {r['group']} | {r['n']} | {rate} | "
                     f"{'`' + r['code'] + '`' if r['code'] else ''} |")
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    m = measure()
    print(json.dumps(m, indent=2) if args.json else as_markdown(m))
    return 0


if __name__ == "__main__":
    sys.exit(main())
