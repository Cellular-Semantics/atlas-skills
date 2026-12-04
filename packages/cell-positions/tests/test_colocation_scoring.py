"""Co-location scoring on the synthetic dataset: profiles, Layer 1, Layer 2, regions, evidence."""

from __future__ import annotations

import json

import numpy as np
import pytest

from cell_positions import relations, scoring
from cell_positions.convert import convert
from cell_positions.evidence import check
from cell_positions.profile import Profile, ProfileMismatch
from cell_positions.territory import Grid, categorise, territory
from conftest import base_spec

LADDER = (50.0, 100.0, 200.0)


@pytest.fixture
def h5ad(data_root, write_spec, tmp_path):
    out = tmp_path / "out.h5ad"
    convert(write_spec(base_spec()), data_root, out)
    return out


@pytest.fixture
def cluster_ds(h5ad, data_root):
    return scoring.load_dataset(h5ad, data_root, "cluster")


@pytest.fixture
def cal(cluster_ds):
    prof = scoring.profile_for(cluster_ds, "cluster", {"ladder_um": LADDER, "ceiling_splits": 3})
    return scoring.run_calibrate(cluster_ds, prof)


# --- profiles ----------------------------------------------------------------------


def test_profile_id_is_stable_and_tracks_every_parameter():
    p = Profile(dataset_id="d", data_sha256="x", level="supertype")
    assert p.profile_id == Profile(dataset_id="d", data_sha256="x", level="supertype").profile_id
    assert p.profile_id != p.with_overrides(contain_high=0.7).profile_id
    assert p.profile_id != p.with_overrides(data_sha256="y").profile_id
    assert Profile.from_dict({**p.as_dict(), "profile_id": p.profile_id}) == p
    with pytest.raises(ValueError, match="does not match"):
        Profile.from_dict({**p.as_dict(), "profile_id": "000000000000"})
    # Same method on other data: categories comparable, raw scores not.
    assert p.same_method(p.with_overrides(dataset_id="e", data_sha256="z"))
    assert not p.same_method(p.with_overrides(ladder_um=(100.0,)))


def test_calibration_refuses_other_data(cal, cluster_ds):
    other = json.loads(json.dumps(cal))
    other["profile"]["data_sha256"] = "elsewhere"
    other["profile_id"] = Profile.from_dict(other["profile"]).profile_id
    with pytest.raises(ProfileMismatch, match="recalibrate"):
        scoring.run_score(cluster_ds, other, [("TX_CLUS_0001", "TX_CLUS_0002")])


# --- Layer 1 -----------------------------------------------------------------------


def test_territory_is_the_smallest_set_holding_the_fraction():
    from scipy import sparse

    row = sparse.csr_matrix(np.array([[5, 1, 3, 1, 0]]))
    assert sorted(territory(row, 0.8).tolist()) == [0, 2]   # 8 of 10 cells
    assert sorted(territory(row, 0.9).tolist()) == [0, 1, 2]


def test_grid_is_anchored_at_the_ccf_origin():
    g1 = Grid(np.array([[10.0, 10, 10], [60.0, 10, 10]]), 50)
    g2 = Grid(np.array([[60.0, 10, 10]]), 50)
    assert g1.voxels[1] == g2.voxels[0]   # same voxel id whatever else is in the data


def test_calibration_shape(cal):
    assert cal["profile_id"] == Profile.from_dict(cal["profile"]).profile_id
    assert {t["name"] for t in cal["types"]} == {f"{k:04d} Cluster_{k}" for k in range(1, 7)}
    for t in cal["types"]:
        assert t["reliable_um"] in LADDER
        assert t["ceiling_source"] == "own" and not t["diffuse"]
        r = t["rungs"]["200"]
        assert 0 < r["floor"] < 0.5 and r["self_overlap"] > 0.5


def test_separate_bands_are_disjoint(cluster_ds, cal):
    doc = scoring.run_score(cluster_ds, cal, [("TX_CLUS_0001", "TX_CLUS_0006")])
    (row,) = doc["rows"]
    assert row["category"] == "disjoint"
    assert row["bhattacharyya"] == 0 and row["contain_a_in_b"] == 0
    assert row["contain_a_in_b_ci"][0] == 0 and row["contain_a_in_b_ci"][1] < 0.05


def test_two_halves_of_one_population_are_equivalent(cluster_ds, cal):
    ds = cluster_ds
    t = ds.types.astype(object).copy()
    one = np.flatnonzero(t == "TX_CLUS_0003")
    t[one[::2]] = "TX_CLUS_0004"  # cluster 4 now = half of cluster 3; real cluster 4 is renamed away
    t[(ds.types == "TX_CLUS_0004")] = "TX_CLUS_0005"
    ds.types = t
    prof = Profile.from_dict(cal["profile"])
    cal2 = scoring.run_calibrate(ds, prof)
    (row,) = scoring.run_score(ds, cal2, [("TX_CLUS_0003", "TX_CLUS_0004")])["rows"]
    assert row["category"] == "≈", row
    assert row["BC_norm"] > 0.9


def test_categories():
    p = Profile(dataset_id="d", data_sha256="x", level="l")
    assert categorise(1.0, 0.9, p) == "≈"
    assert categorise(0.95, 0.2, p) == "a⊂b"
    assert categorise(0.1, 0.85, p) == "b⊂a"
    assert categorise(0.5, 0.1, p) == "partial"
    assert categorise(0.1, 0.1, p) == "disjoint"
    assert categorise(None, 0.9, p) == "not_assessable"


def test_unknown_type_is_refused_by_name(cluster_ds):
    from cell_positions.dataset import DatasetError

    assert scoring.resolve_types(cluster_ds, ["0002 Cluster_2", "TX_CLUS_0003"]) == ["TX_CLUS_0002", "TX_CLUS_0003"]
    with pytest.raises(DatasetError):
        scoring.resolve_types(cluster_ds, ["Cluster two"])


# --- Layer 2 -----------------------------------------------------------------------


def test_layer2_finds_planted_neighbours_and_not_random_ones(cluster_ds, cal):
    ds = cluster_ds
    rng = np.random.default_rng(3)
    # Plant: every cluster-1 cell gets its cluster-2 partner 5 µm away, in a 2 mm x 2 mm section.
    a = np.flatnonzero(ds.types == "TX_CLUS_0001")
    b = np.flatnonzero(ds.types == "TX_CLUS_0002")[: len(a)]
    a = a[: len(b)]
    xy = rng.uniform(0, 2000, (ds.native_um.shape[0], 2))
    xy[b] = xy[a] + 5.0
    ds.native_um = xy
    ds.section = np.full(len(xy), "S")
    prof = Profile.from_dict(cal["profile"]).with_overrides(n_shifts=8, min_pairs=20)
    from cell_positions.neighbours import score_pairs

    planted, random = score_pairs(ds, prof, [("TX_CLUS_0001", "TX_CLUS_0002"), ("TX_CLUS_0003", "TX_CLUS_0004")])
    assert planted["category"] == "enriched" and planted["null_z"] > 5
    assert planted["frac_a_with_b_within_r"] > 0.95
    assert random["category"] in {"neutral", "weakly_enriched", "weakly_depleted"}


# --- regions -----------------------------------------------------------------------


def test_region_terms_paint_and_roll_up(cluster_ds):
    terms = scoring._terms(cluster_ds)
    idx, how = terms.indices("S10")
    assert idx == {10} and how == "painted"
    assert terms.resolve("S10") == "MBA:1010"


def test_region_profile_confined_and_elsewhere(cluster_ds):
    ds = cluster_ds
    prof = scoring.profile_for(ds, "cluster", {"region_min_cells": 30, "secondary_min_cells": 10})
    # Cluster 1 sits in AP voxels 2-7, i.e. structures S10-S13 (AP block 0), spread over ML.
    doc = scoring.run_region_profiles(ds, prof, [("TX_CLUS_0001", None), ("TX_CLUS_0006", "S10")])
    home, away = doc["rows"]
    assert home["region_acronym"].startswith("S1") and home["target_was_main_region"]
    assert home["n_total"] > 0 and home["verdict"] != "not_assessable"
    assert away["verdict"] == "elsewhere" and away["n_inside"] == 0


# --- relations and evidence --------------------------------------------------------


def test_relation_table():
    v = relations.verdict
    assert v("among", {1: "a⊂b"}) == "supports"
    assert v("among", {1: "b⊂a"}) == "contradicts"
    assert v("among", {1: "diffuse"}) == "insufficient"
    assert v("intermingles", {1: "≈", 2: "enriched"}) == "supports"
    assert v("intermingles", {1: "≈"}) == "insufficient"          # Layer 2 missing
    assert v("intermingles", {1: "≈", 2: "depleted"}) == "contradicts"
    assert v("adjacent", {1: "partial", 2: "enriched"}) == "supports"
    assert v("same_region", {1: "disjoint"}) == "contradicts"
    assert v("confined_to_region", {"region": "confined_with_registration_tail"}) == "supports"
    assert v("confined_to_region", {"region": "multi_region"}) == "contradicts"


@pytest.fixture
def evidence(cluster_ds, cal, tmp_path):
    doc = scoring.run_score(cluster_ds, cal, [("TX_CLUS_0001", "TX_CLUS_0006")])
    scores = tmp_path / "scores.json"
    scores.write_text(json.dumps(doc))
    row = doc["rows"][0]
    rec = {
        "claim": "Cluster 1 cells are found among cluster 6 cells.",
        "relation": "among",
        "type_a": {"accession": row["type_a"], "label": row["label_a"]},
        "type_b": {"accession": row["type_b"], "label": row["label_b"]},
        "dataset_id": doc["dataset_id"], "level": doc["level"], "profile_id": doc["profile_id"],
        "results_file": ["scores.json"],
        "tests": [{"test": 1, "result": row["category"], "scale_um": row["scale_um"],
                   "numbers": {"contain_a_in_b": row["contain_a_in_b"], "BC_norm": row["BC_norm"]}}],
        "verdict": "contradicts", "scale_um": row["scale_um"],
        "rationale": "Disjoint territories.",
    }
    path = tmp_path / "x.colocation-evidence.json"

    def write(r):
        path.write_text(json.dumps([r]))
        return path
    return rec, write


def test_good_evidence_passes(evidence):
    rec, write = evidence
    assert check(write(rec)) == []


@pytest.mark.parametrize("mutate, expect", [
    (lambda r: r["type_a"].update(label="0002 Cluster_2"), "is not the taxonomy's"),
    (lambda r: r["type_b"].update(accession="TX_CLUS_0005"), "no layer 1 row"),
    (lambda r: r["tests"][0]["numbers"].update(contain_a_in_b=0.42), "contain_a_in_b = 0.42"),
    (lambda r: r["tests"][0]["numbers"].update(invented_score=1.0), "not a field of the row"),
    (lambda r: r.update(profile_id="0123456789ab"), "profile_id"),
    (lambda r: r.update(verdict="supports"), "gives 'contradicts'"),
    (lambda r: r["tests"][0].update(result="a⊂b"), "but the row says"),
    (lambda r: r.update(results_file=["nowhere.json"]), "not found"),
    (lambda r: r.update(scale_um=1.0), "finer than the coarsest"),
    (lambda r: r.pop("rationale"), "rationale"),
])
def test_bad_evidence_is_caught(evidence, mutate, expect):
    rec, write = evidence
    mutate(rec)
    problems = check(write(rec))
    assert any(expect in p for p in problems), problems


def test_vendored_membership_table_is_the_recorded_one():
    import hashlib
    from importlib import resources

    data = resources.files("cell_positions").joinpath("data/mba_ccf_membership.csv").read_bytes()
    note = resources.files("cell_positions").joinpath("data/PROVENANCE.md").read_text()
    assert hashlib.sha256(data).hexdigest() in note, (
        "mba_ccf_membership.csv changed: update data/PROVENANCE.md with its source and hash")


def test_surface_distance_agrees_with_the_full_transform_within_a_voxel():
    from cell_positions.ccf import AnnotationVolume
    from cell_positions.regions import signed_distance, surface_distance
    from conftest import RES, label_volume

    vol = AnnotationVolume(label_volume(), RES)
    full = signed_distance(vol, {10}).ravel()
    voxels = np.arange(0, full.size, 7)
    fast = surface_distance(vol, {10}, voxels)
    assert (np.sign(fast) <= 0).tolist() == (full[voxels] <= 0).tolist()   # inside is inside
    assert np.abs(fast - full[voxels]).max() <= RES + 1e-6
