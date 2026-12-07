"""`dataset-retrieval check`: the listing log, provenance, consistency and the output file."""

from __future__ import annotations

import copy
import hashlib
import json
import os
import stat

import numpy as np
import pytest
import scipy.sparse as sp

from conftest import FIXTURES, counts, make_adata
from dataset_retrieval import check, cli, portals

LOADED = json.loads((FIXTURES / "records" / "loaded.retrieval.json").read_text())
BLOCKED = json.loads((FIXTURES / "records" / "blocked.retrieval.json").read_text())
URL = LOADED["chosen"][0]["url"]


def listing(accession="GSE124847", kind="dataset", files=None, blockers=None, portal="geo"):
    files = (
        files
        if files is not None
        else [
            {
                "name": "GSE124847_OLM_gene_counts.tsv.gz",
                "url": URL,
                "size_bytes": 10,
                "format": "tsv",
                "role_hint": "counts",
            },
            {
                "name": "GSE124847_OLM_metadata.csv.gz",
                "url": URL.replace("gene_counts", "metadata"),
                "size_bytes": 10,
                "format": "csv",
                "role_hint": "metadata",
            },
            {
                "name": "GSE124847_OLM_tpm.tsv.gz",
                "url": URL.replace("gene_counts", "tpm"),
                "size_bytes": 10,
                "format": "tsv",
                "role_hint": "normalised",
            },
        ]
    )
    return {
        "accession": accession,
        "portal": portal,
        "kind": kind,
        "landing_url": None,
        "files": files,
        "directories": [],
        "blockers": blockers or [],
        "notes": [],
    }


@pytest.fixture
def cache(tmp_path):
    return tmp_path / "cache"


@pytest.fixture
def h5ad(tmp_path):
    """A counts h5ad of 12 x 8 with symbol genes, next to where the record will live."""
    path = tmp_path / "GSE124847.h5ad"
    make_adata(sp.csr_matrix(counts())).write_h5ad(path)
    return path


def record_for(h5ad, **over):
    rec = copy.deepcopy(LOADED)
    rec["output"] = {"h5ad": h5ad.name, "n_cells": 12, "n_genes": 8}
    rec["qc"] = {**rec["qc"], "species_guess": None}
    rec.update(over)
    return rec


def run_check(tmp_path, rec, *flags, name="GSE124847.retrieval.json"):
    path = tmp_path / name
    path.write_text(rec if isinstance(rec, str) else json.dumps(rec))
    return cli.main(["check", str(path), *flags])


def problems_of(capsys):
    return [ln for ln in capsys.readouterr().err.splitlines() if not ln.startswith("UNCHECKED")]


@pytest.fixture
def logged(cache):
    check.log_listing(listing(), directory=cache)


# -- The log -------------------------------------------------------------------------------


def test_list_files_logs_its_listing(capsys, monkeypatch, cache):
    monkeypatch.setattr(portals, "list_files", lambda ident: listing())
    assert cli.main(["list-files", "GSE124847"]) == 0
    (line,) = (cache / "listings.jsonl").read_text().splitlines()
    entry = json.loads(line)
    assert set(entry) == {"logged_at", "accession", "portal", "kind", "files", "blockers"}
    assert entry["accession"] == "GSE124847" and entry["kind"] == "dataset"
    assert entry["files"][0] == {
        "name": "GSE124847_OLM_gene_counts.tsv.gz",
        "url": URL,
        "role_hint": "counts",
    }


def test_the_log_keeps_archive_and_blocker_fields(cache):
    files = [
        {
            "name": "a.txt",
            "url": "u",
            "size_bytes": None,
            "format": "txt_table",
            "role_hint": None,
            "archive": "x_RAW.tar",
            "blocker": "login_required",
        }
    ]
    check.log_listing(listing(files=files), directory=cache)
    (entry,) = check.logged_listings("GSE124847", directory=cache)
    assert entry["files"][0]["archive"] == "x_RAW.tar"
    assert entry["files"][0]["blocker"] == "login_required"


def test_a_failed_listing_is_not_logged(capsys, monkeypatch, cache):
    from dataset_retrieval.common import Blocker

    def boom(ident):
        raise Blocker("not_found", "nope")

    monkeypatch.setattr(portals, "list_files", boom)
    assert cli.main(["list-files", "GSE1"]) == 2
    assert not (cache / "listings.jsonl").exists()


def test_a_log_that_cannot_be_written_does_not_break_list_files(capsys, monkeypatch, tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("not a directory")
    monkeypatch.setenv("DATASET_RETRIEVAL_CACHE", str(blocker / "sub"))
    monkeypatch.setattr(portals, "list_files", lambda ident: listing())
    assert cli.main(["list-files", "GSE124847"]) == 0
    assert json.loads(capsys.readouterr().out)["accession"] == "GSE124847"


def test_the_cache_dir_default_and_override(monkeypatch, tmp_path):
    monkeypatch.delenv("DATASET_RETRIEVAL_CACHE")
    assert check.cache_dir().parts[-2:] == (".cache", "dataset-retrieval")
    monkeypatch.setenv("DATASET_RETRIEVAL_CACHE", str(tmp_path / "x"))
    assert check.cache_dir() == tmp_path / "x"


def test_logged_listings_match_case_insensitively_and_skip_bad_lines(cache):
    check.log_listing(listing(), directory=cache)
    check.log_listing(listing(accession="GSE1"), directory=cache)
    with (cache / "listings.jsonl").open("a") as fh:
        fh.write("not json\n[]\n")
    assert len(check.logged_listings("gse124847", directory=cache)) == 1
    assert check.logged_listings("GSE9", directory=cache) == []


# -- A good record -------------------------------------------------------------------------


def test_a_correct_loaded_record_passes(tmp_path, capsys, logged, h5ad):
    rec = record_for(h5ad)
    rec["output"]["sha256"] = hashlib.sha256(h5ad.read_bytes()).hexdigest()
    assert run_check(tmp_path, rec) == 0
    out = capsys.readouterr()
    assert out.err == ""
    assert json.loads(out.out)["ok"] is True


def test_a_correct_blocked_record_passes(tmp_path, capsys, cache):
    check.log_listing(
        listing(
            accession="SCP795",
            portal="scp",
            files=[
                {
                    "name": "SCP795.expression.txt.gz",
                    "url": "u",
                    "size_bytes": None,
                    "format": "txt_table",
                    "role_hint": "counts",
                    "blocker": "login_required",
                }
            ],
            blockers=[],
        ),
        directory=cache,
    )
    assert run_check(tmp_path, BLOCKED, name="SCP795.retrieval.json") == 0


# -- Schema --------------------------------------------------------------------------------


def test_a_file_that_is_not_json_is_a_problem(tmp_path, capsys):
    assert run_check(tmp_path, "{nope") == 2
    assert problems_of(capsys)[0].startswith("not_json: ")


def test_a_missing_file_is_a_checker_error(tmp_path, capsys):
    assert cli.main(["check", str(tmp_path / "absent.retrieval.json")]) == 1
    assert "ERROR" in capsys.readouterr().err


def test_a_schema_violation_stops_the_check_and_names_the_field(tmp_path, capsys, h5ad):
    rec = record_for(h5ad)
    rec["chosen"][0]["role"] = "everything"
    assert run_check(tmp_path, rec) == 2
    lines = problems_of(capsys)
    assert len(lines) == 1 and lines[0].startswith("schema: chosen[0].role")


def test_a_blocked_record_without_blockers_says_what_to_add(tmp_path, capsys):
    rec = {**BLOCKED, "blockers": []}
    assert run_check(tmp_path, rec) == 2
    (line,) = problems_of(capsys)
    assert line.startswith("schema: blockers:") and "add" in line and "code" in line


def test_loaded_without_qc_is_a_schema_problem(tmp_path, capsys, h5ad):
    rec = record_for(h5ad)
    del rec["qc"]
    assert run_check(tmp_path, rec) == 2
    assert "'qc' is required for this status" in problems_of(capsys)[0]


# -- Provenance ----------------------------------------------------------------------------


def test_an_accession_never_listed(tmp_path, capsys, h5ad):
    assert run_check(tmp_path, record_for(h5ad)) == 2
    (line,) = problems_of(capsys)
    assert line.startswith("never_listed: ") and "list-files" in line


def test_an_invented_chosen_file(tmp_path, capsys, logged, h5ad):
    rec = record_for(h5ad)
    rec["chosen"][0]["name"] = "GSE124847_counts_matrix.csv.gz"
    assert run_check(tmp_path, rec) == 2
    (line,) = problems_of(capsys)
    assert line.startswith("unlisted_file: chosen[0].name")


def test_an_invented_rejected_file(tmp_path, capsys, logged, h5ad):
    rec = record_for(h5ad)
    rec["rejected"][0]["name"] = "GSE124847_made_up.tsv.gz"
    assert run_check(tmp_path, rec) == 2
    assert problems_of(capsys)[0].startswith("unlisted_file: rejected[0].name")


def test_a_recased_name_says_the_real_one(tmp_path, capsys, logged, h5ad):
    rec = record_for(h5ad)
    rec["chosen"][0]["name"] = rec["chosen"][0]["name"].lower()
    assert run_check(tmp_path, rec) == 2
    (line,) = problems_of(capsys)
    assert "unlisted_file: chosen[0].name" in line
    assert "'GSE124847_OLM_gene_counts.tsv.gz'" in line


def test_a_swapped_url(tmp_path, capsys, logged, h5ad):
    rec = record_for(h5ad)
    rec["chosen"][0]["url"] = rec["chosen"][0]["url"].replace("GSE124847", "GSE124848")
    assert run_check(tmp_path, rec) == 2
    assert problems_of(capsys)[0].startswith("url_mismatch: chosen[0].url")


def test_a_null_url_is_fine(tmp_path, capsys, logged, h5ad):
    rec = record_for(h5ad)
    rec["chosen"][0]["url"] = None
    assert run_check(tmp_path, rec) == 0


def test_the_accession_matches_in_any_case(tmp_path, capsys, logged, h5ad):
    assert run_check(tmp_path, record_for(h5ad, accession="gse124847")) == 0


def test_a_name_from_any_listing_of_the_accession_counts(tmp_path, capsys, cache, h5ad):
    check.log_listing(listing(files=[]), directory=cache)
    check.log_listing(listing(), directory=cache)
    assert run_check(tmp_path, record_for(h5ad)) == 0


def test_no_provenance_skips_the_listing_checks(tmp_path, capsys, h5ad):
    rec = record_for(h5ad)
    rec["chosen"][0]["name"] = "invented.tsv.gz"
    assert run_check(tmp_path, rec, "--no-provenance") == 0


def test_a_local_record_needs_no_listing(tmp_path, capsys, h5ad):
    rec = record_for(h5ad, portal="local")
    rec["chosen"][0]["name"] = "my.h5ad"
    assert run_check(tmp_path, rec) == 0


# -- Consistency ---------------------------------------------------------------------------


@pytest.mark.parametrize("kind", ["normalised_total", "log_normalised", "scaled", "unknown"])
def test_a_counts_role_on_a_normalised_qc_kind(tmp_path, capsys, logged, h5ad, kind):
    rec = record_for(h5ad)
    rec["qc"]["kind"] = kind
    assert run_check(tmp_path, rec, "--no-output") == 2
    (line,) = problems_of(capsys)
    assert line.startswith("counts_claim_mismatch: chosen[0]")


def test_a_counts_role_without_usable_counts(tmp_path, capsys, logged, h5ad):
    rec = record_for(h5ad)
    rec["qc"]["usable_counts"] = None
    assert run_check(tmp_path, rec, "--no-output") == 2
    assert problems_of(capsys)[0].startswith("counts_claim_mismatch: ")


def test_normalised_data_with_no_counts_role_is_fine(tmp_path, capsys, logged, h5ad):
    rec = record_for(h5ad)
    rec["chosen"][0]["role"] = "other"
    rec["qc"].update(kind="log_normalised", usable_counts=None)
    assert run_check(tmp_path, rec, "--no-output") == 0


def taxonomy_listing(cache):
    check.log_listing(
        listing(accession="CCN20230722", portal="abc", kind="taxonomy_reference", files=[]),
        directory=cache,
    )


def test_a_taxonomy_cannot_be_loaded(tmp_path, capsys, cache, h5ad):
    taxonomy_listing(cache)
    rec = record_for(h5ad, accession="CCN20230722", chosen=[], rejected=[])
    rec["chosen"] = [{"name": "x", "url": None, "role": "other", "reason": "r"}]
    assert run_check(tmp_path, rec, "--no-output") == 2
    assert any(ln.startswith("taxonomy_loaded: ") for ln in problems_of(capsys))


def test_a_taxonomy_reported_as_blocked_passes(tmp_path, capsys, cache):
    taxonomy_listing(cache)
    rec = {
        "schema_version": "1",
        "accession": "CCN20230722",
        "portal": "abc",
        "landing_url": None,
        "status": "blocked",
        "chosen": [],
        "rejected": [],
        "blockers": [{"code": "taxonomy_reference", "detail": "A taxonomy, not a dataset."}],
    }
    assert run_check(tmp_path, rec, name="CCN20230722.retrieval.json") == 0


def test_a_login_walled_file_cannot_be_loaded(tmp_path, capsys, cache, h5ad):
    files = [
        {
            "name": "SCP795.expression.txt.gz",
            "url": "u",
            "size_bytes": None,
            "format": "txt_table",
            "role_hint": "counts",
            "blocker": "login_required",
        }
    ]
    check.log_listing(listing(accession="SCP795", portal="scp", files=files), directory=cache)
    rec = record_for(h5ad, accession="SCP795", portal="scp", rejected=[])
    rec["chosen"] = [
        {"name": "SCP795.expression.txt.gz", "url": "u", "role": "counts", "reason": "r"}
    ]
    assert run_check(tmp_path, rec) == 2
    (line,) = problems_of(capsys)
    assert line.startswith("ignored_listing_blocker: ") and "login_required" in line
    assert "'local'" in line


def test_files_the_user_downloaded_past_the_wall_are_a_local_record(
    tmp_path, capsys, cache, h5ad
):
    # The skill's way through a login wall: the user signs in, downloads, and gives
    # local paths. The record keeps the accession with portal "local" and passes.
    files = [
        {
            "name": "SCP795.expression.txt.gz",
            "url": "u",
            "size_bytes": None,
            "format": "txt_table",
            "role_hint": "counts",
            "blocker": "login_required",
        }
    ]
    check.log_listing(listing(accession="SCP795", portal="scp", files=files), directory=cache)
    rec = record_for(h5ad, accession="SCP795", portal="local", rejected=[])
    rec["chosen"] = [
        {
            "name": "expression.txt.gz",
            "url": None,
            "role": "counts",
            "reason": "downloaded by the user after signing in",
        }
    ]
    assert run_check(tmp_path, rec) == 0, problems_of(capsys)


def test_a_listing_level_blocker_cannot_be_ignored(tmp_path, capsys, cache, h5ad):
    check.log_listing(
        listing(blockers=[{"code": "manual", "message": "ask the owner"}]), directory=cache
    )
    assert run_check(tmp_path, record_for(h5ad)) == 2
    assert problems_of(capsys)[0].startswith("ignored_listing_blocker: ")


# -- The output file -----------------------------------------------------------------------


def test_a_missing_output_is_unchecked_not_a_problem(tmp_path, capsys, logged):
    rec = record_for(tmp_path / "gone.h5ad")
    assert run_check(tmp_path, rec) == 0
    assert "UNCHECKED output.h5ad" in capsys.readouterr().err


def test_an_absolute_output_path_is_used_as_is(tmp_path, capsys, logged, h5ad):
    rec = record_for(h5ad)
    rec["output"]["h5ad"] = str(h5ad)
    sub = tmp_path / "elsewhere"
    sub.mkdir()
    assert run_check(sub, rec) == 0


def test_a_relative_output_is_next_to_the_record(tmp_path, capsys, logged, h5ad):
    sub = tmp_path / "records"
    sub.mkdir()
    rec = record_for(h5ad)
    rec["output"]["h5ad"] = "../GSE124847.h5ad"
    assert run_check(sub, rec) == 0


@pytest.mark.parametrize(
    "field,value,shown",
    [
        ("n_cells", 13, "output.n_cells"),
        ("n_genes", 9, "output.n_genes"),
    ],
)
def test_a_wrong_shape(tmp_path, capsys, logged, h5ad, field, value, shown):
    rec = record_for(h5ad)
    rec["output"][field] = value
    assert run_check(tmp_path, rec) == 2
    (line,) = problems_of(capsys)
    assert line.startswith(f"output_mismatch: {shown} is {value}")


def test_a_qc_kind_that_lies_about_the_file(tmp_path, capsys, logged, h5ad):
    rec = record_for(h5ad)
    rec["qc"]["kind"] = "log_normalised"
    rec["chosen"][0]["role"] = "other"
    assert run_check(tmp_path, rec) == 2
    assert any(
        "qc.kind is 'log_normalised' in the record, 'counts'" in ln
        for ln in problems_of(capsys)
    )


def test_a_gene_id_type_that_lies(tmp_path, capsys, logged, h5ad):
    rec = record_for(h5ad)
    rec["qc"]["gene_id_type"] = "ensembl"
    assert run_check(tmp_path, rec) == 2
    assert problems_of(capsys)[0].startswith("output_mismatch: qc.gene_id_type")


def test_usable_counts_that_lies(tmp_path, capsys, logged, h5ad):
    rec = record_for(h5ad)
    rec["qc"]["usable_counts"] = "raw.X"
    assert run_check(tmp_path, rec) == 2
    assert problems_of(capsys)[0].startswith("output_mismatch: qc.usable_counts")


def test_a_matrix_the_file_does_not_have(tmp_path, capsys, logged, h5ad):
    rec = record_for(h5ad)
    rec["qc"]["matrix_used"] = "raw.X"
    assert run_check(tmp_path, rec) == 2
    assert any("has no raw.X" in ln for ln in problems_of(capsys))


def test_counts_in_raw_x_with_normalised_x(tmp_path, capsys, cache):
    """The CELLxGENE shape: X normalised, counts in raw.X; matrix_used raw.X is right."""
    a = make_adata(np.log1p(counts().astype(np.float32)))
    a.raw = make_adata(sp.csr_matrix(counts()))
    path = tmp_path / "GSE124847.h5ad"
    a.write_h5ad(path)
    check.log_listing(listing(), directory=cache)
    rec = record_for(path)
    rec["qc"].update(matrix_used="raw.X", usable_counts="raw.X")
    assert run_check(tmp_path, rec) == 0
    rec["qc"]["matrix_used"] = "X"  # X is log-normalised: kind 'counts' is then wrong
    assert run_check(tmp_path, rec) == 2


def test_a_wrong_sha256(tmp_path, capsys, logged, h5ad):
    rec = record_for(h5ad)
    rec["output"]["sha256"] = "0" * 64
    assert run_check(tmp_path, rec) == 2
    assert problems_of(capsys)[0].startswith("output_mismatch: output.sha256")


def test_a_file_over_4_gib_is_not_hashed(tmp_path, capsys, logged, h5ad, monkeypatch):
    monkeypatch.setattr(check, "MAX_HASH_BYTES", 10)
    rec = record_for(h5ad)
    rec["output"]["sha256"] = "0" * 64
    assert run_check(tmp_path, rec) == 0
    assert "UNCHECKED output.sha256" in capsys.readouterr().err


def test_no_output_does_not_open_the_file(tmp_path, capsys, logged, h5ad):
    rec = record_for(h5ad)
    rec["output"]["n_cells"] = 999
    assert run_check(tmp_path, rec, "--no-output") == 0
    assert capsys.readouterr().err == ""


def test_a_file_that_is_not_an_h5ad_is_a_problem(tmp_path, capsys, logged):
    (tmp_path / "GSE124847.h5ad").write_text("not hdf5")
    assert run_check(tmp_path, record_for(tmp_path / "GSE124847.h5ad")) == 2
    assert problems_of(capsys)[0].startswith("output_mismatch: output.h5ad")


def test_a_blocked_record_never_opens_an_output(tmp_path, capsys, cache):
    assert run_check(tmp_path, BLOCKED, "--no-provenance", name="SCP795.retrieval.json") == 0


def test_an_unreadable_log_is_never_listed_not_an_error(tmp_path, capsys, cache, h5ad):
    cache.mkdir()
    log = cache / "listings.jsonl"
    log.write_text("")
    os.chmod(log, 0)
    try:
        code = run_check(tmp_path, record_for(h5ad))
    finally:
        os.chmod(log, stat.S_IRUSR | stat.S_IWUSR)
    assert code == 2
    assert problems_of(capsys)[0].startswith("never_listed: ")


def test_check_is_in_the_parser():
    args = cli.build_parser().parse_args(
        ["check", "x.retrieval.json", "--no-provenance", "--no-output"]
    )
    assert args.no_provenance and args.no_output
