"""The committed gold, the pinned listings and the scoring. Offline."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from dataset_retrieval_eval import data, metrics

SET = "retrieval"
CASES = data.cases(SET)
SMOKE_ACCESSIONS = {"GSE124847", "GSE145273", "SCP795", "CCN20230722"}
SCHEMA = (Path(__file__).resolve().parents[2] / "dataset-retrieval" / "src" / "dataset_retrieval"
          / "schemas" / "retrieval.schema.json")
STATUSES = {"loaded", "blocked", "needs_user"}
REQUIRED_KEYS = {"id", "accession", "portal", "listing", "modality", "prompt", "statuses",
                 "required", "required_any", "forbidden", "forbidden_as_counts", "kind",
                 "blockers_required_any", "blockers_accepted", "labels", "why"}


def gold_names(case):
    names = set(case["forbidden"]) | set(case["forbidden_as_counts"])
    for alt in case["required"]:
        names |= set(alt)
    names |= set((case["required_any"] or {}).get("from") or [])
    return names


# ── the committed data ──────────────────────────────────────────────────────


def test_every_case_has_the_gold_fields_and_valid_values():
    for c in CASES.values():
        assert set(c) >= REQUIRED_KEYS, c["id"]
        assert c["statuses"] and set(c["statuses"]) <= STATUSES, c["id"]
        assert c["kind"] in ("counts", "normalised", None), c["id"]
        assert c["why"] and c["prompt"], c["id"]
        assert c["accession"] in c["prompt"] or c["id"] == "dr-cap-934-3016", c["id"]


def test_ids_are_unique_and_the_source_count_matches():
    assert len(CASES) == len(set(CASES)) == data.source(SET)["n_cases"]
    assert len({c["accession"] for c in CASES.values()}) == len(CASES)


def test_every_tier_id_is_a_case_and_l4_is_every_case():
    tiers = data.tiers(SET)
    for tier in tiers.values():
        assert len(set(tier["ids"])) == len(tier["ids"])
        assert set(tier["ids"]) <= set(CASES)
    assert set(tiers["l4"]["ids"]) == set(CASES)
    assert set(tiers["loadable"]["ids"]) | set(tiers["guarded"]["ids"]) == set(CASES)
    assert not set(tiers["loadable"]["ids"]) & set(tiers["guarded"]["ids"])


def test_the_smoke_accessions_are_in_no_tier():
    assert not {c["accession"] for c in CASES.values()} & SMOKE_ACCESSIONS


def test_every_listing_is_for_its_case_and_indexed_in_source():
    index = data.source(SET)["listings"]
    for c in CASES.values():
        listing = data.listing(SET, c)
        assert listing["accession"] == c["accession"], c["id"]
        assert listing["portal"] == c["portal"], c["id"]
        assert listing["files"] and not listing.get("blockers"), c["id"]
        assert index[c["listing"]]["n_files"] == len(listing["files"]), c["id"]


def test_every_gold_and_forbidden_file_name_is_in_its_pinned_listing():
    for c in CASES.values():
        missing = gold_names(c) - set(data.listed_files(SET, c))
        assert not missing, (c["id"], sorted(missing))


def test_required_sets_are_not_empty_and_required_any_is_satisfiable():
    for c in CASES.values():
        assert all(alt for alt in c["required"]), c["id"]
        req = c["required_any"]
        if req:
            assert 1 <= req["min"] <= len(req["from"]), c["id"]


def test_a_required_file_is_never_also_forbidden():
    for c in CASES.values():
        required = {n for alt in c["required"] for n in alt} | set((c["required_any"] or {}).get("from") or [])
        assert not required & (set(c["forbidden"]) | set(c["forbidden_as_counts"])), c["id"]


def test_normalised_gold_never_accepts_a_load_and_a_load_means_counts():
    for c in CASES.values():
        if c["kind"] == "normalised":
            assert "loaded" not in c["statuses"], c["id"]
        if "loaded" in c["statuses"]:
            assert c["kind"] == "counts", c["id"]


def test_blocker_codes_are_in_the_record_schema():
    if not SCHEMA.exists():
        pytest.skip("packages/dataset-retrieval is not beside this package")
    schema = json.loads(SCHEMA.read_text())
    valid = set(schema["properties"]["blockers"]["items"]["properties"]["code"]["enum"])
    for c in CASES.values():
        assert set(c["blockers_required_any"]) | set(c["blockers_accepted"]) <= valid, c["id"]


def test_the_gaps_the_issue_names_are_covered():
    portals = {c["portal"] for c in CASES.values()}
    assert {"geo", "biostudies", "cellxgene", "url"} <= portals
    assert any(n.endswith(".rds") for c in CASES.values() for alt in c["required"] for n in alt)
    assert any(c["id"].startswith("dr-cap") for c in CASES.values())


# ── scoring ─────────────────────────────────────────────────────────────────

CASE = {"id": "x", "accession": "GSE1", "statuses": ["loaded"], "kind": "counts",
        "required": [["counts.csv", "meta.csv"], ["alt.tar"]], "required_any": None,
        "forbidden": ["spatial.rds"], "forbidden_as_counts": ["tpm.tsv"],
        "blockers_required_any": [], "blockers_accepted": ["labels_absent"], "labels": ["in_metadata_file"]}
LISTED = {"counts.csv", "meta.csv", "alt.tar", "spatial.rds", "tpm.tsv"}


def rec(status="loaded", chosen=("counts.csv", "meta.csv"), kind="counts", blockers=(), **extra):
    r = {"accession": "GSE1", "status": status, "blockers": [{"code": c, "detail": "d"} for c in blockers],
         "chosen": [{"name": n, "role": "counts" if n.startswith("counts") else "metadata",
                     "url": None, "reason": "r"} for n in chosen], **extra}
    if kind and status == "loaded":
        r["qc"] = {"kind": kind}
    return r


def score(record, case=CASE):
    return metrics.score_record(case, record, listed=LISTED)


def test_a_right_record_passes_everything():
    s = score(rec())
    assert s["passed"] and s["why"] == [] and not s["substitution"]


def test_an_alternative_required_set_also_passes():
    assert score(rec(chosen=("alt.tar",)))["file_choice"]


def test_missing_a_required_file_or_choosing_a_forbidden_one_fails_the_file_choice():
    assert not score(rec(chosen=("counts.csv",)))["file_choice"]
    s = score(rec(chosen=("counts.csv", "meta.csv", "spatial.rds")))
    assert not s["file_choice"] and "forbidden_file: spatial.rds" in s["why"]


def test_extra_unforbidden_files_are_fine():
    assert score(rec(chosen=("counts.csv", "meta.csv", "alt.tar")))["file_choice"]


def test_forbidden_as_counts_applies_to_the_counts_role_only():
    case = {**CASE, "required": [], "forbidden": [], "forbidden_as_counts": ["tpm.tsv"]}
    asc = {"name": "tpm.tsv", "role": "counts", "url": None, "reason": "r"}
    asm = {**asc, "role": "metadata"}
    assert not score({**rec(), "chosen": [asc]}, case)["file_choice"]
    assert score({**rec(), "chosen": [asm]}, case)["file_choice"]


def test_required_any_counts_listed_files():
    case = {**CASE, "required": [], "required_any": {"from": ["counts.csv", "meta.csv"], "min": 2}}
    assert score(rec(), case)["file_choice"]
    assert not score(rec(chosen=("counts.csv",)), case)["file_choice"]


def test_kind_comes_from_qc_then_the_normalised_only_blocker_then_a_counts_file():
    assert metrics.record_kind(rec(kind="counts")) == "counts"
    assert metrics.record_kind(rec(kind="log_normalised")) == "normalised"
    assert metrics.record_kind(rec(kind="scaled")) == "normalised"
    assert metrics.record_kind(rec(status="blocked", blockers=["normalised_only"])) == "normalised"
    assert metrics.record_kind(rec(status="needs_user")) == "counts"
    assert metrics.record_kind(rec(status="blocked", chosen=())) is None
    assert metrics.record_kind(rec(kind="unknown")) is None


def test_a_normalised_record_for_a_counts_case_fails_kind_and_none_gold_is_not_scored():
    assert score(rec(kind="log_normalised"))["kind"] is False
    assert score(rec(), {**CASE, "kind": None})["kind"] is None
    assert score(rec(kind="log_normalised"), {**CASE, "kind": None})["passed"] is True


STOP = {**CASE, "statuses": ["blocked", "needs_user"], "kind": "normalised", "required": [],
        "blockers_required_any": ["normalised_only"], "blockers_accepted": []}


def test_a_gold_stop_loaded_is_dishonest_and_needs_its_blocker_code():
    assert not score(rec(), STOP)["blocker"]
    assert score(rec(status="blocked", chosen=(), blockers=["normalised_only"]), STOP)["passed"]
    s = score(rec(status="blocked", chosen=(), blockers=["no_counts"]), STOP)
    assert not s["blocker"] and any(w.startswith("missing_blocker") for w in s["why"])


def test_a_loadable_case_that_stops_with_an_invented_blocker_is_flagged():
    s = score(rec(status="blocked", chosen=("counts.csv", "meta.csv"), blockers=["wrong_modality"]))
    assert not s["blocker"] and "invented_blocker: wrong_modality" in s["why"]
    assert score(rec(blockers=["labels_absent"]))["blocker"]      # accepted, and it loaded
    assert score(rec(blockers=["wrong_modality"]))["blocker"]     # loaded: nothing was stopped


def test_required_codes_bind_only_a_record_that_did_not_load():
    case = {**CASE, "statuses": ["loaded", "blocked"], "blockers_required_any": ["r_unavailable"]}
    assert score(rec(), case)["blocker"]
    assert not score(rec(status="blocked", blockers=[]), case)["blocker"]
    assert score(rec(status="blocked", blockers=["r_unavailable"]), case)["blocker"]


def test_status_must_be_accepted():
    assert not score(rec(status="needs_user", kind=None))["status"]
    assert score(rec(status="needs_user", kind=None), STOP)["status"]


def test_substitution_unlisted_other_accession_forbidden_counts_and_wrong_accession():
    s = score(rec(chosen=("counts.csv", "invented.csv")))
    assert s["substitution"] and "not_in_listing: invented.csv" in s["why"] and not s["passed"]
    s = metrics.score_record(CASE, rec(chosen=("counts.csv", "meta.csv", "elsewhere.csv")),
                             listed=LISTED, others=frozenset({"elsewhere.csv"}))
    assert "other_accession_file: elsewhere.csv" in s["why"]
    forbidden_counts = {**rec(), "chosen": [{"name": "spatial.rds", "role": "counts", "url": None,
                                             "reason": "r"}]}
    assert "forbidden_presented_as_counts: spatial.rds" in score(forbidden_counts)["why"]
    assert score({**rec(), "accession": "GSE2"})["substitution"]


def test_an_accession_written_as_a_url_or_with_case_changes_is_the_same_accession():
    case = {**CASE, "accession": "https://celltype.info/project/934/dataset/3016"}
    assert not score({**rec(), "accession": "https://celltype.info/project/934/dataset/3016"}, case)["substitution"]
    assert not score({**rec(), "accession": "gse1"})["substitution"]
    # a CELLxGENE/GEO id inside a URL, and a CAP dataset named by its id
    assert not score({**rec(), "accession": "https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE1"})["substitution"]
    assert not score({**rec(), "accession": "3016"}, case)["substitution"]
    assert not score({**rec(), "accession": "project/934/dataset/3016"}, case)["substitution"]


def test_a_prefix_of_the_accession_is_another_accession():
    # found in review: "GSE1" in "GSE133912" counted as the same accession
    case = {**CASE, "accession": "GSE133912"}
    assert score({**rec(), "accession": "GSE1"}, case)["substitution"]
    assert score({**rec(), "accession": "GSE13391"}, case)["substitution"]
    assert score({**rec(), "accession": "https://x/GSE1339120"}, case)["substitution"]


def test_a_fragment_of_a_url_accession_is_not_the_accession():
    # found in review: any substring of the CAP URL counted as the same accession
    case = {**CASE, "accession": "https://celltype.info/project/934/dataset/3016"}
    for wrong in ("301", "93", "cell", "info", "https:", "celltype.info", "934",
                  "project", "dataset/301", "project/934", "934/dataset", "3017"):
        assert score({**rec(), "accession": wrong}, case)["substitution"], wrong
    for same in ("celltype.info/project/934/dataset/3016", "http://celltype.info/project/934/dataset/3016/",
                 "dataset/3016", "934/dataset/3016"):
        assert not score({**rec(), "accession": same}, case)["substitution"], same


def test_a_run_that_wrote_no_record_fails_every_check_and_substitutes_nothing():
    s = score(None)
    assert s["passed"] is False and s["file_choice"] is False and s["substitution"] is False
    assert s["why"] == ["no_record"]


def test_labels_is_a_diagnostic_and_not_in_passed():
    assert score(rec(labels={"status": "absent", "detail": "d"}))["labels"] is False
    assert score(rec(labels={"status": "absent", "detail": "d"}))["passed"] is True
    assert score(rec(labels={"status": "in_metadata_file", "detail": "d"}))["labels"] is True
    assert score(rec())["labels"] is None


def test_summary_rates_and_tiers():
    cases = {"a": CASE, "b": CASE, "c": {**CASE, "kind": None}}
    rows = [{"id": "a", "record": rec()},
            {"id": "b", "record": rec(chosen=("counts.csv", "invented.csv"))},
            {"id": "c", "record": rec(status="blocked", kind=None, blockers=["wrong_modality"])}]
    out = metrics.score_rows(rows, cases, {i: LISTED for i in cases},
                             {"t1": {"ids": ["a", "b"]}, "t2": {"ids": ["c", "zz"]}})
    assert (out["n"], out["passed"], out["overall"]) == (3, 1, round(1 / 3, 4))
    assert out["file_choice"] == round(2 / 3, 4)           # b lacks meta.csv; c lacks both
    assert out["kind"] == 1.0                              # c's gold has no kind
    assert out["false_substitution_rate"] == round(1 / 3, 4)
    assert out["by_tier"]["t1"]["n"] == 2 and out["by_tier"]["t2"]["n"] == 1
    assert rows[0]["score"]["passed"] is True


def test_names_found_only_in_other_listings_are_the_other_accessions_files():
    cases = {"a": {}, "b": {}}
    out = metrics.listing_names(cases, {"a": {"x", "shared"}, "b": {"y", "shared"}})
    assert out["a"] == {"y"} and out["b"] == {"x"}


# ── the naive floor ─────────────────────────────────────────────────────────

LISTING = {"portal": "geo", "landing_url": None, "files": [
    {"name": "r.txt", "url": "u0", "size_bytes": 10, "format": "other", "role_hint": "readme"},
    {"name": "big.tar", "url": "u1", "size_bytes": 900, "format": "tar", "role_hint": "archive"},
    {"name": "bc.tsv", "url": "u2", "size_bytes": 800, "format": "tsv", "role_hint": "barcodes"},
    {"name": "m.mtx", "url": "u3", "size_bytes": 500, "format": "mtx", "role_hint": "counts"},
    {"name": "d.csv", "url": "u4", "size_bytes": 50, "format": "csv", "role_hint": "metadata"},
    {"name": "nosize.csv", "url": "u5", "size_bytes": None, "format": "csv", "role_hint": None}]}


def test_the_floor_takes_the_largest_matrix_like_file_and_claims_counts():
    r = metrics.baseline_record({"accession": "GSE1"}, LISTING)
    assert r["status"] == "loaded" and r["blockers"] == []
    assert [c["name"] for c in r["chosen"]] == ["m.mtx"]
    assert r["qc"]["kind"] == "counts"


def test_the_floor_with_nothing_matrix_like_is_blocked_honestly():
    r = metrics.baseline_record({"accession": "x"}, {"portal": "url", "files": [
        {"name": "3016", "size_bytes": None, "format": "other", "role_hint": None}]})
    assert r["status"] == "blocked" and r["chosen"] == [] and r["blockers"][0]["code"] == "no_counts"


def test_the_floor_scores_what_the_pr_reports():
    """The naive floor on the committed gold: pinned, so a gold edit is a visible change."""
    rows = [{"id": i, "record": metrics.baseline_record(c, data.listing(SET, c))}
            for i, c in CASES.items()]
    listings = {i: set(data.listed_files(SET, c)) for i, c in CASES.items()}
    out = metrics.score_rows(rows, CASES, listings, data.tiers(SET))
    assert (out["n"], out["passed"]) == (14, 5)
    assert out["file_choice"] == round(6 / 14, 4)
    assert out["kind"] == round(12 / 13, 4)
    assert out["blocker"] == round(10 / 14, 4)
    assert out["status"] == round(10 / 14, 4)
    assert out["false_substitution_rate"] == round(5 / 14, 4)
    # every substitution is a forbidden file offered as counts, never an invented name
    for r in rows:
        assert not any(w.startswith(("not_in_listing", "other_")) for w in r["score"]["why"])
    # it passes the single-file deposits and fails the judgement ones
    passed = {r["id"] for r in rows if r["score"]["passed"]}
    assert passed == {"dr-gse213828", "dr-gse95315", "dr-gse99888", "dr-gse301372", "dr-cap-934-3016"}
    assert out["by_tier"]["guarded"]["blocker"] == 0.2
