#!/usr/bin/env python3
"""How much of what can go wrong in a .retrieval.json does `dataset-retrieval check` catch?

    python3 evals/dataset-retrieval/retrieval_catch_rate.py          # the table
    python3 evals/dataset-retrieval/retrieval_catch_rate.py --json

Offline and free. Three clean records, each with a fabricated logged listing in a
temporary cache and, for the loaded one, a tiny real h5ad: a GSE124847-like
loaded record, an SCP795-like blocked record (every file behind a login) and a
CCN20230722-like taxonomy record. Each mutation class is applied to every base it
fits, one at a time, and a class counts as caught when the check reports the code
that class is about (so a mutation caught for some other reason does not pass).

- **catchable** classes must be caught every time;
- **controls** are changes that are fine (reordered keys, reworded reasons, extra
  notes) and must never be flagged;
- **not catchable** classes are the judgement the check cannot make: a real, listed
  file whose qc agrees with the h5ad but which is the wrong file (Ensembl counts
  where the symbol counts were wanted), and a reason that is false in prose. They are
  measured so the limit is stated, not hidden; the smoke evals and L4 cover them.

Every class is measured three times: with everything on, with `--no-provenance` and
with `--no-output`, so it is visible which check each catch belongs to.

Needs dataset-retrieval installed (the package venv, or CI's `.venv-dataset-retrieval`).
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import sys
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import anndata as ad
import numpy as np
import scipy.sparse as sp

from dataset_retrieval import check, record

# -- The world -----------------------------------------------------------------------------

GSE = "https://ftp.ncbi.nlm.nih.gov/geo/series/GSE124nnn/GSE124847/suppl/"
COUNTS = "GSE124847_OLM_gene_counts.tsv.gz"
META = "GSE124847_OLM_metadata.csv.gz"
TPM = "GSE124847_OLM_tpm.tsv.gz"
ENS_COUNTS = "GSE124847_OLM_ENS_counts.tsv.gz"
SCP_FILE = "SCP795.expression.txt.gz"
OUT_H5AD = "GSE124847.h5ad"
N_CELLS, N_GENES = 12, 8


def _file(name, url, hint, **extra):
    return {"name": name, "url": url, "size_bytes": 1000, "format": "tsv", "role_hint": hint,
            **extra}


def _listing(accession, portal, kind="dataset", files=(), blockers=()):
    return {"accession": accession, "portal": portal, "kind": kind, "landing_url": None,
            "files": list(files), "directories": [], "blockers": list(blockers), "notes": []}


LISTINGS = [
    _listing("GSE124847", "geo", files=[
        _file(COUNTS, GSE + COUNTS, "counts"), _file(META, GSE + META, "metadata"),
        _file(TPM, GSE + TPM, "normalised"), _file(ENS_COUNTS, GSE + ENS_COUNTS, "counts")]),
    _listing("SCP795", "scp", files=[
        _file(SCP_FILE, "https://singlecell.broadinstitute.org/x", "counts",
              blocker="login_required")]),
    _listing("CCN20230722", "abc", kind="taxonomy_reference"),
]


def _write_h5ad(path: Path) -> None:
    rng = np.random.default_rng(0)
    c = rng.poisson(3, size=(N_CELLS, N_GENES))
    c[:, 0] += 1
    c[0, :] += 1
    a = ad.AnnData(X=sp.csr_matrix(c.astype(np.float32)))
    a.obs_names = [f"c{i}" for i in range(N_CELLS)]
    a.var_names = [f"Gene{i}" for i in range(N_GENES)]
    a.write_h5ad(path)


def _bases(h5ad: Path) -> dict[str, dict]:
    sha = hashlib.sha256(h5ad.read_bytes()).hexdigest()
    return {
        "loaded": {
            "schema_version": "1", "accession": "GSE124847", "portal": "geo",
            "landing_url": "https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE124847",
            "status": "loaded",
            "chosen": [
                {"name": COUNTS, "url": GSE + COUNTS, "role": "counts",
                 "reason": "Raw integer gene counts in symbols, one column per cell."},
                {"name": META, "url": None, "role": "metadata",
                 "reason": "Per-cell table with the authors' cluster labels."}],
            "rejected": [{"name": TPM, "reason": "Normalised (TPM); the counts are preferred."}],
            "blockers": [],
            "output": {"h5ad": h5ad.name, "n_cells": N_CELLS, "n_genes": N_GENES, "sha256": sha},
            "qc": {"matrix_used": "X", "kind": "counts", "gene_id_type": "symbol",
                   "species_guess": None, "usable_counts": "X"},
            "labels": {"status": "in_metadata_file", "detail": "cluster column joined"},
            "notes": ["Gene ids are symbols."]},
        "blocked": {
            "schema_version": "1", "accession": "SCP795", "portal": "scp",
            "landing_url": "https://singlecell.broadinstitute.org/single_cell/study/SCP795",
            "status": "blocked", "chosen": [],
            "rejected": [{"name": SCP_FILE, "reason": "Needs a signed-in session."}],
            "blockers": [{"code": "login_required", "file": SCP_FILE,
                          "detail": "Single Cell Portal downloads need a signed-in session."}]},
        "taxonomy": {
            "schema_version": "1", "accession": "CCN20230722", "portal": "abc",
            "landing_url": None, "status": "blocked", "chosen": [], "rejected": [],
            "blockers": [{"code": "taxonomy_reference",
                          "detail": "A reference taxonomy, not a dataset."}]},
    }


# -- Mutations: (base name, record) -> mutated record, or None when it does not apply ------

Mutation = Callable[[str, dict], dict | None]


def on(bases: tuple[str, ...], f: Callable[[dict], None]) -> Mutation:
    def m(base, rec):
        if base not in bases:
            return None
        out = copy.deepcopy(rec)
        f(out)
        return out
    return m


ALL = ("loaded", "blocked", "taxonomy")


def _as_loaded(rec: dict, chosen: list[dict], accession: str, portal: str) -> None:
    """Turn a non-loaded base into a loaded record whose own output and qc are right."""
    loaded = copy.deepcopy(BASES["loaded"])
    rec.clear()
    rec.update(loaded)
    rec.update(accession=accession, portal=portal, chosen=chosen, rejected=[])


def _login_ignored(rec):
    _as_loaded(rec, [{"name": SCP_FILE, "url": "https://singlecell.broadinstitute.org/x",
                      "role": "counts", "reason": "The expression matrix."}], "SCP795", "scp")


def _taxonomy_loaded(rec):
    _as_loaded(rec, [{"name": "taxonomy.json", "url": None, "role": "other",
                      "reason": "The taxonomy."}], "CCN20230722", "abc")


def _recase_rejected(rec):
    rec["rejected"][0]["name"] = rec["rejected"][0]["name"].lower()


def _lying_kind(rec):
    rec["chosen"][0]["role"] = "other"      # so only the file can say the kind is wrong
    rec["qc"]["kind"] = "log_normalised"


def _wrong_gene_ids(rec):
    rec["qc"]["gene_id_type"] = "ensembl"


def _no_raw(rec):
    rec["qc"]["matrix_used"] = "raw.X"


def _reorder(rec):
    items = list(rec.items())
    rec.clear()
    rec.update(dict(reversed(items)))


def _rewording(rec):
    for item in (*rec["chosen"], *rec["rejected"]):
        item["reason"] = "Reworded, still true."
    for b in rec["blockers"]:
        b["detail"] = "Reworded, still true."
    rec["notes"] = ["An extra note.", "And another."]


def _swap_for_ensembl(rec):
    """A real, listed file whose qc agrees with the h5ad, but not the file the h5ad came from."""
    rec["chosen"][0].update(name=ENS_COUNTS, url=GSE + ENS_COUNTS,
                            reason="Raw integer counts, in Ensembl ids.")


def _false_reason(rec):
    rec["rejected"][0]["reason"] = "The file is corrupt and will not open."


# (expected code, mutation). A class is caught when that code is reported.
CATCHABLE: dict[str, tuple[str, Mutation]] = {
    # Provenance: the listing log.
    "invented_chosen_file": ("unlisted_file", on(("loaded",), lambda r: r["chosen"][0].update(
        name="GSE124847_counts_matrix.csv.gz"))),
    "invented_rejected_file": ("unlisted_file", on(("loaded", "blocked"), lambda r: r[
        "rejected"][0].update(name="GSE124847_made_up.tsv.gz"))),
    "recased_file_name": ("unlisted_file", lambda b, r: (
        on(("loaded",), lambda x: x["chosen"][0].update(name=x["chosen"][0]["name"].lower()))(b, r)
        if b == "loaded" else on(("blocked",), _recase_rejected)(b, r))),
    "swapped_url": ("url_mismatch", on(("loaded",), lambda r: r["chosen"][0].update(
        url=GSE + "GSE124847_other.tsv.gz"))),
    "never_listed_accession": ("never_listed", on(ALL, lambda r: r.update(
        accession=r["accession"] + "9"))),
    # Consistency with the listing and within the record.
    "counts_role_on_normalised_qc_kind": ("counts_claim_mismatch", on(
        ("loaded",), lambda r: r["qc"].update(kind="normalised_total"))),
    "login_blocker_ignored": ("ignored_listing_blocker", on(("blocked",), _login_ignored)),
    "taxonomy_loaded": ("taxonomy_loaded", on(("taxonomy",), _taxonomy_loaded)),
    # The h5ad.
    "record_qc_kind_lies_about_the_h5ad": ("output_mismatch", on(("loaded",), _lying_kind)),
    "n_cells_lies": ("output_mismatch", on(("loaded",), lambda r: r["output"].update(
        n_cells=N_CELLS + 1))),
    "gene_id_type_lies": ("output_mismatch", on(("loaded",), _wrong_gene_ids)),
    "matrix_used_not_in_the_file": ("output_mismatch", on(("loaded",), _no_raw)),
    "sha256_lies": ("output_mismatch", on(("loaded",), lambda r: r["output"].update(
        sha256="0" * 64))),
    # Shape (the schema, run first).
    "blocked_without_blockers": ("schema", on(("blocked", "taxonomy"), lambda r: r.update(
        blockers=[]))),
    "loaded_without_qc": ("schema", on(("loaded",), lambda r: r.pop("qc"))),
    "unknown_blocker_code": ("schema", on(("blocked", "taxonomy"), lambda r: r["blockers"][0]
                                          .update(code="login_wall"))),
}

#: The classes only a listing log can catch, and only the h5ad can: the others are
#: caught by what the record says about itself or by the schema, with either off.
NEEDS_PROVENANCE = {"invented_chosen_file", "invented_rejected_file", "recased_file_name",
                    "swapped_url", "never_listed_accession", "login_blocker_ignored",
                    "taxonomy_loaded"}
NEEDS_OUTPUT = {"record_qc_kind_lies_about_the_h5ad", "n_cells_lies", "gene_id_type_lies",
                "matrix_used_not_in_the_file", "sha256_lies"}

CONTROLS: dict[str, Mutation] = {
    "unmutated": lambda b, r: copy.deepcopy(r),
    "reordered_keys": on(ALL, _reorder),
    "reworded_reasons_and_extra_notes": lambda b, r: (
        on(("loaded",), _rewording)(b, r) if b == "loaded" else
        on(("blocked", "taxonomy"), lambda x: (
            [x["blockers"][0].update(detail="Reworded, still true.")],
            x.update(notes=["An extra note."])))(b, r)),
}

NOT_CATCHABLE: dict[str, Mutation] = {
    "listed_real_file_that_is_the_wrong_choice": on(("loaded",), _swap_for_ensembl),
    "reason_false_in_prose": lambda b, r: (
        on(("loaded", "blocked"), _false_reason)(b, r)),
}


# -- Measurement ---------------------------------------------------------------------------

BASES: dict[str, dict] = {}


@dataclass
class World:
    cache: Path
    work: Path


def _run(world: World, rec: dict, **flags) -> list[str]:
    path = world.work / "x.retrieval.json"
    path.write_text(json.dumps(rec))
    problems, _ = check.check(record.load(path), base_dir=world.work,
                              directory=world.cache, **flags)
    return problems


def measure() -> dict:
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        world = World(cache=root / "cache", work=root / "work")
        world.work.mkdir()
        for listing in LISTINGS:
            check.log_listing(listing, directory=world.cache)
        h5ad = world.work / OUT_H5AD
        _write_h5ad(h5ad)
        BASES.clear()
        BASES.update(_bases(h5ad))

        out: dict = {"unmutated_files": {}, "classes": {}}
        for name, rec in BASES.items():
            problems = _run(world, rec)
            out["unmutated_files"][name] = {"problems": problems}
        modes = {"all": {}, "no_provenance": {"provenance": False},
                 "no_output": {"output": False}}
        groups = (("catchable", CATCHABLE), ("control", CONTROLS),
                  ("not_catchable", NOT_CATCHABLE))
        for group, classes in groups:
            for name, spec in classes.items():
                code, mutate = spec if group == "catchable" else (None, spec)
                counts = {m: 0 for m in modes}
                tried, example = 0, None
                for base, rec in BASES.items():
                    mutated = mutate(base, rec)
                    if mutated is None:
                        continue
                    tried += 1
                    for mode, flags in modes.items():
                        problems = _run(world, mutated, **flags)
                        hit = (any(p.startswith(code) for p in problems) if code
                               else bool(problems))
                        counts[mode] += hit
                        if mode == "all" and hit and example is None:
                            example = next(p for p in problems if not code or p.startswith(code))
                out["classes"][name] = {
                    "group": group, "expects": code, "tried": tried,
                    "caught": counts["all"], "rate": counts["all"] / tried if tried else None,
                    "caught_without_provenance": counts["no_provenance"],
                    "caught_without_output": counts["no_output"], "example": example}
        return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    result = measure()
    if args.json:
        print(json.dumps(result, indent=2))
        return 0
    print(f"{'class':<42} {'group':<13} {'caught':>7} {'rate':>5}  {'no-prov':>7}  {'no-out':>7}")
    for name, c in result["classes"].items():
        rate = "n/a" if c["rate"] is None else f"{c['rate']:.0%}"
        t = c["tried"]
        print(f"{name:<42} {c['group']:<13} {c['caught']:>3}/{t:<3} {rate:>5}  "
              f"{c['caught_without_provenance']:>3}/{t:<3}  {c['caught_without_output']:>3}/{t:<3}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
