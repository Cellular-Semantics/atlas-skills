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


# --- fixes from the review of #84 ---------------------------------------------------


def test_no_voxel_sits_on_the_region_boundary():
    """Distances are to the boundary between voxels: the outermost voxels inside
    are half a voxel in, never 0 (a 0 was binned as outside but counted as inside)."""
    from cell_positions.ccf import AnnotationVolume
    from cell_positions.regions import signed_distance, surface_distance
    from conftest import RES, label_volume

    vol = AnnotationVolume(label_volume(), RES)
    voxels = np.arange(vol.labels.size)
    inside = (vol.labels == 10).ravel()
    for d in (surface_distance(vol, {10}, voxels), signed_distance(vol, {10}).ravel()):
        assert (d != 0).all()
        assert ((d < 0) == inside).all()
        assert d[inside].max() == pytest.approx(-RES / 2)
        assert d[~inside].min() == pytest.approx(RES / 2)


def test_cells_counted_inside_are_in_the_inside_bins(cluster_ds):
    prof = scoring.profile_for(cluster_ds, "cluster", {"region_min_cells": 30, "secondary_min_cells": 10})
    doc = scoring.run_region_profiles(cluster_ds, prof, [("TX_CLUS_0001", None), ("TX_CLUS_0003", None)])
    for row in doc["rows"]:
        in_bins = sum(b["n_cells"] for b in row["density_profile"] if b["to_um"] is not None and b["to_um"] <= 0)
        assert in_bins == row["n_inside"] > 0


def test_calibration_at_another_level_is_refused(cal, h5ad, data_root, tmp_path, capsys):
    from cell_positions.cli import main

    ds = scoring.load_dataset(h5ad, data_root, "supertype")
    with pytest.raises(ProfileMismatch, match="level"):
        scoring.profile_from_calibration(cal, ds)
    cal_path = tmp_path / "cal.json"
    cal_path.write_text(json.dumps(cal))
    rc = main(["region-profile", str(h5ad), "--data-root", str(data_root), "--level", "supertype",
               "--calibration", str(cal_path), "--type", "TX_SUPT_0001"])
    assert rc == 2 and "calibration is at cluster" in capsys.readouterr().out


def test_calibrate_takes_cells_just_below_the_ccf_origin(cluster_ds):
    cluster_ds.ccf_um[np.flatnonzero(cluster_ds.has_ccf)[:5]] = [-12.0, -3.0, -1.0]
    prof = scoring.profile_for(cluster_ds, "cluster", {"ladder_um": LADDER, "ceiling_splits": 2})
    cal = scoring.run_calibrate(cluster_ds, prof)
    assert all("top1_recovery" in r for r in cal["rungs"].values())


def test_region_profile_without_regions_is_a_dataset_error(cluster_ds):
    from cell_positions.dataset import DatasetError

    cluster_ds.parcellation_index = None
    prof = scoring.profile_for(cluster_ds, "cluster")
    with pytest.raises(DatasetError, match="parcellation_index"):
        scoring.run_region_profiles(cluster_ds, prof, [("TX_CLUS_0001", None)])


def test_written_output_takes_numpy_arrays(tmp_path, capsys):
    from cell_positions.cli import _write

    out = tmp_path / "x.json"
    assert _write({"a": np.arange(3), "b": np.float32(0.5)}, str(out), {}) == 0
    assert json.loads(out.read_text()) == {"a": [0, 1, 2], "b": 0.5}


def test_pairs_file_skips_indented_comments_and_crlf(cal, h5ad, data_root, tmp_path, capsys):
    from cell_positions.cli import main

    cal_path = tmp_path / "cal.json"
    cal_path.write_text(json.dumps(cal))
    pairs = tmp_path / "pairs.tsv"
    pairs.write_bytes(b"  # a comment\r\nTX_CLUS_0001\tTX_CLUS_0006\r\n\r\n")
    rc = main(["score", str(h5ad), "--data-root", str(data_root), "--calibration", str(cal_path),
               "--pairs-file", str(pairs)])
    out = capsys.readouterr().out
    assert rc == 0, out
    assert len(json.loads(out)["rows"]) == 1


def test_layer2_counts_match_a_cell_by_cell_count():
    from scipy.spatial import cKDTree

    from cell_positions.neighbours import _section_counts

    rng = np.random.default_rng(1)
    xy = rng.random((600, 2)) * 400
    codes = rng.integers(0, 3, 600)
    prof = Profile(dataset_id="d", data_sha256="x", level="cluster")
    got = _section_counts(xy, codes, [0, 0], [1, 2], prof, observed=True)
    tree = cKDTree(xy)
    a = np.flatnonzero(codes == 0)
    for b in (1, 2):
        within = sum(bool((codes[tree.query_ball_point(xy[i], prof.radius_um)] == b).any()) for i in a)
        local = np.mean([(codes[tree.query_ball_point(xy[i], prof.shift_um)] == b).mean() for i in a])
        _e, n_a, w, loc = got[(0, b)]
        assert (n_a, w) == (len(a), within) and loc == pytest.approx(local)


@pytest.fixture
def region_evidence(cluster_ds, tmp_path):
    prof = scoring.profile_for(cluster_ds, "cluster", {"region_min_cells": 30, "secondary_min_cells": 10})
    doc = scoring.run_region_profiles(cluster_ds, prof, [("TX_CLUS_0001", None)], include_profile=False)
    (tmp_path / "regions.json").write_text(json.dumps(doc, default=scoring._json_default))
    row = doc["rows"][0]
    rec = {"claim": "Cluster 1 is confined to its region.", "relation": "confined_to_region",
           "type_a": {"accession": row["type"], "label": row["label"]},
           "region": {"curie": row["region"], "acronym": row["region_acronym"]},
           "dataset_id": doc["dataset_id"], "level": doc["level"], "profile_id": doc["profile_id"],
           "results_file": ["regions.json"], "tests": [{"test": "region", "result": row["verdict"]}],
           "verdict": relations.verdict("confined_to_region", {"region": row["verdict"]}),
           "rationale": "Constructed for the test."}
    path = tmp_path / "r.colocation-evidence.json"

    def write(r):
        path.write_text(json.dumps([r]))
        return path
    return rec, write


def test_region_acronym_must_be_the_rows(region_evidence):
    rec, write = region_evidence
    assert check(write(rec)) == []
    rec["region"]["acronym"] = "S99"
    assert any("region acronym 'S99'" in p for p in check(write(rec)))


def test_scale_on_a_test_is_optional_but_the_record_scale_must_be_the_coarsest(evidence):
    rec, write = evidence
    rec["tests"][0].pop("scale_um")
    assert check(write(rec)) == []
    rec["scale_um"] = rec["scale_um"] * 2
    assert any("not the coarsest" in p for p in check(write(rec)))


# --- region verdicts, faster pair scoring, census, neighbour matrix ----------------


def test_confined_needs_most_of_the_type_inside_or_in_the_tail():
    from cell_positions.regions import region_verdict

    prof = Profile(dataset_id="d", data_sha256="x", level="cluster")
    # Yao cluster 3798 against LGd: dense there, but 30 inside and 42 in the tail of 155.
    assert region_verdict(155, 30, 42, 83, 0, 0, 137.0, 137.0, prof) == "scattered"
    # Yao cluster 3800 against LGd: 2 of 140 inside, 16 in its own main region (SCm).
    assert region_verdict(140, 2, 12, 126, 0, 16, 10.1, 20.0, prof) == "elsewhere"
    assert region_verdict(1922, 1401, 518, 3, 0, 0, 516.0, 516.0, prof) == "confined_with_registration_tail"
    assert region_verdict(200, 60, 20, 30, 90, 0, 50.0, 50.0, prof) == "multi_region"
    assert relations.verdict("confined_to_region", {"region": "scattered"}) == "contradicts"


def test_pair_scores_match_a_cell_by_cell_count(cal, cluster_ds):
    from cell_positions.territory import Scorer

    prof = scoring.profile_from_calibration(cal, cluster_ds)
    regions = scoring._cell_regions(cluster_ds, prof)
    scorer = Scorer(cluster_ds, prof, cal, region_names=regions)
    a, b = "TX_CLUS_0002", "TX_CLUS_0003"
    row = scorer.score(a, b)
    grid = scorer.grid(row["scale_um"])
    types = cluster_ds.types[cluster_ds.has_ccf].astype(str)
    dense = {t: np.bincount(grid.col[types == t], minlength=grid.n_cols) for t in (a, b)}
    terr_b = territory(scorer._row(grid, b), 0.9)
    assert row["contain_a_in_b"] == round(dense[a][terr_b].sum() / dense[a].sum(), 5)
    reg = regions[cluster_ds.has_ccf]
    fa = {r: np.mean(reg[types == a] == r) for r in np.unique(reg)}
    fb = {r: np.mean(reg[types == b] == r) for r in np.unique(reg)}
    for s in row["top_shared_regions"]:
        assert s["shared"] == round(min(fa[s["region"]], fb[s["region"]]), 4)
    assert row["top_shared_regions"][0]["shared"] == round(max(min(fa[r], fb[r]) for r in fa), 4)


def test_census_counts_and_categories(cluster_ds):
    prof = scoring.profile_for(cluster_ds, "cluster", {"census_min_cells": 5, "census_min_enrichment": 1.5})
    doc = scoring.run_census(cluster_ds, prof, "D0")
    assert doc["region_acronym"] == "D0" and [s["structure"] for s in doc["structures"]] == ["S10", "S11", "S12", "S13"]
    has = cluster_ds.has_ccf
    pidx = cluster_ds.parcellation_index[has]
    types = cluster_ds.types[has].astype(str)
    for r in doc["rows"]:
        here = (types == r["type"]) & (pidx == int(r["structure"][1:]))
        assert r["n_in"] == int(here.sum()) and r["n_type"] == int((types == r["type"]).sum())
    # Cluster 1 lies in AP block 0, spread over its four structures along ML.
    c1 = [r for r in doc["rows"] if r["type"] == "TX_CLUS_0001"]
    assert len(c1) == 4 and all(r["frac_region"] > 0.95 and r["category"] == "within_region" for r in c1)
    loose = scoring.run_census(cluster_ds, prof.with_overrides(census_specific_share=0.2), "D0")
    assert {r["category"] for r in loose["rows"] if r["type"] == "TX_CLUS_0001"} == {"specific"}


def test_region_groups_are_the_terms_inside_the_region():
    from cell_positions.census import region_groups, smallest_group
    from cell_positions.regions import CcfTerms

    rollup = {"G:ab": ("complete", ["S:a", "S:b"]), "G:abc": ("partial", ["S:a", "S:b", "S:c"]),
              "G:all": ("complete", ["S:a", "S:b", "S:c", "S:d"]), "G:out": ("complete", ["S:c", "S:x"]),
              "G:one": ("complete", ["S:d"])}
    terms = CcfTerms({}, {}, {}, {}, rollup)
    groups = region_groups(terms, {"S:a", "S:b", "S:c", "S:d"}, {"S:a", "S:b", "S:c", "S:d", "S:x"})
    assert set(groups) == {"G:ab", "G:abc"}
    assert smallest_group(groups, "S:a") == "G:ab" and smallest_group(groups, "S:c") == "G:abc"
    assert smallest_group(groups, "S:d") is None


def test_neighbour_matrix_agrees_with_pair_scores(cluster_ds):
    from scipy.spatial import cKDTree

    from cell_positions.neighbours import neighbour_matrix, score_pairs

    prof = scoring.profile_for(cluster_ds, "cluster", {"n_shifts": 3})
    types = ["TX_CLUS_0001", "TX_CLUS_0002", "TX_CLUS_0003"]
    m = neighbour_matrix(cluster_ds, prof, types)
    pair = score_pairs(cluster_ds, prof, [(types[0], types[1])])[0]
    assert m["n_pairs_observed"][0][1] == pair["n_pairs_observed"]
    assert m["n_pairs_observed"][1][0] == pair["n_pairs_observed_b_to_a"]
    assert m["clq"][0][1] == pytest.approx(pair["clq_a_to_b"], abs=1e-4)
    assert m["frac_with_partner_within_r"][0][1] == pytest.approx(pair["frac_a_with_b_within_r"], abs=1e-5)
    # The diagonal leaves each cell out of its own neighbours.
    t = cluster_ds.types.astype(str)
    self_edges = 0
    for sec in np.unique(cluster_ds.section):
        s = cluster_ds.section == sec
        xy, ts = cluster_ds.native_um[s], t[s]
        nn = cKDTree(xy).query(xy[ts == types[0]], k=prof.knn_k + 1)[1][:, 1:]
        self_edges += int((ts[nn] == types[0]).sum())
    assert m["n_pairs_observed"][0][0] == self_edges


def test_census_and_neighbour_matrix_commands(h5ad, data_root, capsys):
    from cell_positions.cli import main

    rc = main(["census", str(h5ad), "--data-root", str(data_root), "--level", "cluster", "--region", "D1"])
    out = capsys.readouterr().out
    assert rc == 0, out
    assert json.loads(out)["kind"] == "cell-positions region census"
    rc = main(["neighbour-matrix", str(h5ad), "--data-root", str(data_root), "--level", "cluster",
               "--type", "TX_CLUS_0001", "0002 Cluster_2"])
    out = capsys.readouterr().out
    assert rc == 0, out
    assert [t["type"] for t in json.loads(out)["types"]] == ["TX_CLUS_0001", "TX_CLUS_0002"]


def test_memory_estimate_covers_every_measurement():
    from pathlib import Path

    from cell_positions.resources import FITS

    rec = Path(__file__).resolve().parents[3] / "evals" / "cell-positions" / "memory.json"
    if not rec.exists():
        pytest.skip("no recorded measurements")
    from cell_positions.resources import NEIGHBOUR_MATRIX_GB_PER_TYPE2

    doc = json.loads(rec.read_text())
    rows = [r for r in doc["rows"] if r["exit"] == 0]
    assert {r["command"] for r in rows} == set(FITS)
    for r in rows:
        a, b = FITS[r["command"]]
        assert a + b * r["n_cells"] / 1e6 >= r["peak_gb"], r   # the line alone, before headroom
    a, b = FITS["neighbour-matrix"]
    for r in doc["wide"]["rows"]:                              # neighbour-matrix with thousands of types
        line = a + b * r["n_cells"] / 1e6 + NEIGHBOUR_MATRIX_GB_PER_TYPE2 * r["n_types"] ** 2
        assert line >= r["peak_gb"], r


def test_available_memory_is_read_from_the_os_reports():
    from cell_positions.resources import parse_meminfo, parse_vm_stat

    vm = ("Mach Virtual Memory Statistics: (page size of 16384 bytes)\nPages free:  100000.\n"
          "Pages active:  5.\nPages inactive:  50000.\nPages speculative:  10000.\n")
    assert parse_vm_stat(vm) == pytest.approx(160000 * 16384 / 1e9)
    assert parse_meminfo("MemTotal: 100 kB\nMemAvailable:    2048000 kB\n") == pytest.approx(2048000 * 1024 / 1e9)
    assert parse_vm_stat("nonsense") is None and parse_meminfo("") is None


def test_resources_command(h5ad, capsys, monkeypatch):
    from cell_positions import resources
    from cell_positions.cli import main

    monkeypatch.setattr(resources, "available_gb", lambda: 0.1)
    monkeypatch.setattr(resources, "total_gb", lambda: 64.0)
    rc = main(["resources", str(h5ad), "--command", "calibrate", "census"])
    doc = json.loads(capsys.readouterr().out)
    assert rc == 0 and doc["n_cells"] == 2400 and [c["command"] for c in doc["commands"]] == ["calibrate", "census"]
    assert doc["status"] == "tight"   # 2,400 cells need more than 0.1 GB once the interpreter is counted
    monkeypatch.setattr(resources, "total_gb", lambda: 0.2)
    assert main(["resources", str(h5ad)]) == 3
    assert json.loads(capsys.readouterr().out)["status"] == "too_large"


# --- fixes from the review of 0.3.0 and the resources check --------------------------


def test_region_verdict_list_is_the_schemas():
    from cell_positions import schemas
    from cell_positions.regions import VERDICTS

    enum = schemas.load("region_profiles")["properties"]["rows"]["items"]["properties"]["verdict"]["enum"]
    assert set(VERDICTS) == set(enum)


def test_knn_leaves_the_cell_out_when_cells_share_a_position():
    from scipy.spatial import cKDTree

    from cell_positions.neighbours import _knn

    xy = np.array([[0.0, 0.0], [0.0, 0.0], [0.0, 0.0], [5.0, 0.0], [9.0, 0.0]])
    own = np.array([0, 1, 2])
    nn = _knn(cKDTree(xy), xy, own, 3)
    assert nn.shape == (3, 3)
    assert all(o not in row for o, row in zip(own, nn, strict=True))
    assert all(set(row[:2]) == {0, 1, 2} - {o} for o, row in zip(own, nn, strict=True))


def test_neighbour_matrix_refuses_a_type_twice_and_the_command_merges_them(cluster_ds, h5ad, data_root, capsys):
    from cell_positions.cli import main
    from cell_positions.neighbours import _call, neighbour_matrix

    prof = scoring.profile_for(cluster_ds, "cluster", {"n_shifts": 3})
    with pytest.raises(ValueError, match="more than once"):
        neighbour_matrix(cluster_ds, prof, ["TX_CLUS_0001", "TX_CLUS_0002", "TX_CLUS_0001"])
    rc = main(["neighbour-matrix", str(h5ad), "--data-root", str(data_root), "--level", "cluster",
               "--type", "TX_CLUS_0001", "0001 Cluster_1", "TX_CLUS_0002"])
    doc = json.loads(capsys.readouterr().out)
    assert rc == 0 and [t["type"] for t in doc["types"]] == ["TX_CLUS_0001", "TX_CLUS_0002"]
    # Each category is the one its written (rounded) numbers give.
    for i in range(2):
        for j in range(2):
            ab = {"n_pairs_observed": doc["n_pairs_observed"][i][j], "null_z": doc["null_z"][i][j], "clq": doc["clq"][i][j]}
            assert doc["category"][i][j] == _call(ab, prof)


def test_census_keeps_a_group_when_one_member_has_no_cells(cluster_ds):
    terms = scoring._terms(cluster_ds)
    terms.rollup["MBA:9999"] = ("complete", ["MBA:1010", "MBA:1011"])
    cluster_ds.has_ccf = cluster_ds.has_ccf & (cluster_ds.parcellation_index != 11)   # S11 empty here
    prof = scoring.profile_for(cluster_ds, "cluster", {"census_min_cells": 5, "census_min_enrichment": 1.5})
    from cell_positions.census import census

    doc = census(cluster_ds, terms, prof, "D0")
    s10 = next(s for s in doc["structures"] if s["structure"] == "S10")
    assert "S11" not in [s["structure"] for s in doc["structures"]]
    assert s10["group_curie"] == "MBA:9999"
    assert all(not str(r["main_region"]).endswith("unassigned") for r in doc["rows"])


def test_job_memory_limits_are_read():
    from pathlib import Path

    from cell_positions.resources import cgroup_memory, slurm_memory_gb

    files = {"/sys/fs/cgroup/slurm/job_1/memory.max": "4000000000", "/sys/fs/cgroup/slurm/job_1/memory.current": "1000000000",
             "/sys/fs/cgroup/slurm/memory.max": "max", "/sys/fs/cgroup/memory.max": "max"}
    assert cgroup_memory("0::/slurm/job_1\n", read=lambda p: files.get(str(p))) == (4.0, 1.0)
    v1 = {"/sys/fs/cgroup/memory/docker/abc/memory.limit_in_bytes": "2000000000",
          "/sys/fs/cgroup/memory/memory.limit_in_bytes": str(2 ** 63 - 4096)}
    assert cgroup_memory("5:memory:/docker/abc\n", read=lambda p: v1.get(str(p))) == (2.0, None)
    assert cgroup_memory("0::/\n", root=Path("/nowhere"), read=lambda p: None) is None
    assert slurm_memory_gb({"SLURM_MEM_PER_NODE": "8000"}) == pytest.approx(8000 * 1024 ** 2 / 1e9)
    assert slurm_memory_gb({"SLURM_MEM_PER_CPU": "2000", "SLURM_CPUS_ON_NODE": "4"}) == pytest.approx(8000 * 1024 ** 2 / 1e9)
    assert slurm_memory_gb({}) is None


def test_the_tightest_limit_wins_and_wide_matrices_cost_more(h5ad, monkeypatch):
    from cell_positions import resources

    monkeypatch.setattr(resources, "total_gb", lambda: 256.0)
    monkeypatch.setattr(resources, "available_gb", lambda: 200.0)
    monkeypatch.setattr(resources, "cgroup_memory", lambda *a, **k: None)
    monkeypatch.setenv("SLURM_MEM_PER_NODE", "4096")
    lim = resources.limits()
    assert lim["limit_source"] == "slurm" and lim["limit_gb"] == pytest.approx(4.29, abs=0.01)
    assert lim["available_gb"] == lim["limit_gb"]
    assert resources.limits(limit_gb=2.0)["limit_source"] == "given"
    assert resources.estimate_gb("neighbour-matrix", 10 ** 6, 5000) > resources.estimate_gb("neighbour-matrix", 10 ** 6) + 10
    assert resources.estimate_gb("score", 10 ** 6, 5000) == resources.estimate_gb("score", 10 ** 6)


def test_all_types_takes_the_region_given(h5ad, data_root, capsys):
    from cell_positions.cli import main

    rc = main(["region-profile", str(h5ad), "--data-root", str(data_root), "--level", "supertype",
               "--all-types", "--region", "S10", "--no-density"])
    out = capsys.readouterr().out
    assert rc == 0, out
    rows = json.loads(out)["rows"]
    assert rows and all(r["region_acronym"] == "S10" and not r["target_was_main_region"] for r in rows)
