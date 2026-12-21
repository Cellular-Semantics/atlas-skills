"""Domain calls on synthetic sections whose answers are known by construction.

Each section is a jittered lattice of cells 20 µm apart over a 3 x 2 mm
rectangle; the midline is at x = 1500 µm, and a cell's CCF medio-lateral
coordinate is its x shifted so that x = 1500 lands on MIDLINE_ML_UM. A type is
painted onto the lattice by a probability per cell.
"""

from __future__ import annotations

import numpy as np
import pytest

from cell_positions import domains, schemas
from cell_positions.ccf import MIDLINE_ML_UM

W, H, STEP, MID = 3000.0, 2000.0, 20.0, 1500.0
N_SECTIONS = 4


def lattice(seed: int = 0, scale: float = 1.0, keep: float = 1.0):
    rng = np.random.default_rng(seed)
    gx, gy = np.meshgrid(np.arange(0, W, STEP), np.arange(0, H, STEP), indexing="ij")
    one = np.column_stack([gx.ravel(), gy.ravel()])
    xy, sec = [], []
    for s in range(N_SECTIONS):
        p = one + rng.uniform(-STEP / 3, STEP / 3, one.shape)
        p = p[rng.random(len(p)) < keep]
        xy.append(p)
        sec += [f"S{s}"] * len(p)
    return np.vstack(xy) * scale, np.array(sec), rng


def disc(xy, cx, cy, r, scale=1.0):
    return np.hypot(xy[:, 0] - cx * scale, xy[:, 1] - cy * scale) <= r * scale


def paint(rng, prob):
    return rng.random(len(prob)) < prob


def measure(xy, sec, is_t, mirror="none", ml=None, structure=None, n_null=3, scale=1.0, **over):
    spacing = domains.cell_spacing(xy, sec)
    prof = domains.DomainProfile("synthetic", "0" * 64, "cluster", spacing, mirror=mirror, n_null=n_null, **over)
    meas = domains.Measurer(domains.Cells(xy, sec, structure, ml), prof)
    return domains.call_domains(meas, [("T", is_t)])[0], prof


def ml_of(xy, scale=1.0):
    return MIDLINE_ML_UM + (xy[:, 0] - MID * scale)


# --- classes -------------------------------------------------------------------

def test_disc_is_discrete():
    xy, sec, rng = lattice()
    r, _ = measure(xy, sec, paint(rng, np.where(disc(xy, 800, 1000, 150), 0.8, 0.0)))
    assert r["kind"] == "discrete"
    assert r["frac_in_domain"] > 0.9 and r["contrast_unbounded"]
    assert r["patches_per_section"] == 1


def test_uniform_is_broad():
    xy, sec, rng = lattice()
    r, _ = measure(xy, sec, paint(rng, np.full(len(xy), 0.03)))
    assert r["kind"] == "broad"


def test_bump_without_edge_is_graded():
    xy, sec, rng = lattice()
    d = np.hypot(xy[:, 0] - 1500, xy[:, 1] - 1000)
    r, _ = measure(xy, sec, paint(rng, 0.02 + 0.4 * np.exp(-0.5 * (d / 250) ** 2)))
    assert r["kind"] == "graded"


def test_sheet_is_elongated():
    xy, sec, rng = lattice()
    band = np.abs(xy[:, 0] - 1000) <= 50
    r, _ = measure(xy, sec, paint(rng, np.where(band, 0.8, 0.0)))
    assert r["kind"] == "discrete"
    assert r["elongation"] > 5
    disc_r, _ = measure(xy, sec, paint(rng, np.where(disc(xy, 800, 1000, 150), 0.8, 0.0)))
    assert disc_r["elongation"] < 2


def test_few_cells_not_assessable():
    xy, sec, rng = lattice()
    is_t = np.zeros(len(xy), dtype=bool)
    is_t[rng.choice(len(xy), 12, replace=False)] = True
    r, _ = measure(xy, sec, is_t)
    assert r["kind"] == "not_assessable" and "reason" in r


def test_null_is_recorded():
    xy, sec, rng = lattice()
    r, _ = measure(xy, sec, paint(rng, np.where(disc(xy, 800, 1000, 150), 0.8, 0.0)), n_null=3)
    assert r["null"]["n"] == 3
    # Random cells rarely keep a patch, so the null's contrast is usually 0.
    assert r["null"]["contrast_max"] < 5


def test_contrast_not_above_null_is_broad():
    prof = domains.DomainProfile("d", "0" * 64, "cluster", 12.5)
    row = {"contrast": 40.0, "contrast_unbounded": False, "frac_in_domain": 0.8, "domain_tissue_frac": 0.05}
    assert domains.classify(row, prof) == "discrete"
    assert domains.classify({**row, "null": {"contrast_max": 39.0}}, prof) == "discrete"
    assert domains.classify({**row, "null": {"contrast_max": 40.0}}, prof) == "broad"


def test_unbounded_null_makes_broad():
    prof = domains.DomainProfile("d", "0" * 64, "cluster", 12.5)
    row = {"contrast": None, "contrast_unbounded": True, "frac_in_domain": 0.9, "domain_tissue_frac": 0.05}
    assert domains.classify(row, prof) == "discrete"
    null = {"n": 5, "n_unbounded": 1, "contrast_max": None, "contrast_median": 3.0}
    assert domains.classify({**row, "null": null}, prof) == "broad"
    spread_only = {"n": 5, "n_spread": 5, "n_unbounded": 0, "contrast_max": None, "contrast_median": None}
    assert domains.classify({**row, "null": spread_only}, prof) == "discrete"


def test_spread_null_draw_does_not_force_broad():
    """A random draw whose domain is most of the tissue has nothing beyond it: not a floor."""
    xy, sec, rng = lattice()
    d = np.hypot(xy[:, 0] - 1500, xy[:, 1] - 1000)
    r, _ = measure(xy, sec, paint(rng, 0.02 + 0.4 * np.exp(-0.5 * (d / 250) ** 2)), n_null=10)
    assert r["null"]["n_spread"] >= 1
    assert r["kind"] == "graded"


def test_null_does_not_depend_on_the_other_types():
    xy, sec, rng = lattice()
    a = paint(rng, np.where(disc(xy, 800, 1000, 150), 0.3, 0.02))
    b = paint(rng, np.full(len(xy), 0.03))
    spacing = domains.cell_spacing(xy, sec)
    prof = domains.DomainProfile("synthetic", "0" * 64, "cluster", spacing, n_null=3)
    meas = domains.Measurer(domains.Cells(xy, sec), prof)
    alone = domains.call_domains(meas, [("A", a)])[0]
    second = domains.call_domains(meas, [("B", b), ("A", a)])[1]
    assert alone["null"] == second["null"]


def test_call_domains_takes_a_generator():
    xy, sec, rng = lattice()
    masks = {"A": paint(rng, np.where(disc(xy, 800, 1000, 150), 0.8, 0.0)), "B": paint(rng, np.full(len(xy), 0.03))}
    meas = domains.Measurer(domains.Cells(xy, sec), domains.DomainProfile("s", "0" * 64, "c", 20.0, n_null=0))
    rows = domains.call_domains(meas, ((t, m) for t, m in masks.items()))
    assert [r["kind"] for r in rows] == ["discrete", "broad"]


def test_section_index_matches_a_scan():
    _, sec, _ = lattice()
    idx = domains.section_index(sec)
    assert sorted(idx) == sorted(set(sec))
    for s, m in idx.items():
        assert np.array_equal(np.sort(m), np.flatnonzero(sec == s))


def test_layout_min_judged_is_a_profile_field():
    a = domains.DomainProfile("d", "0" * 64, "cluster", 12.5)
    assert a.profile_id != a.with_overrides(layout_min_judged=0.6).profile_id


# --- scale and density ---------------------------------------------------------------

@pytest.mark.parametrize("scale,keep", [(10.0, 1.0), (1.0, 0.5)])
def test_same_class_at_other_scale_and_density(scale, keep):
    for make, want in [(lambda xy, s: np.where(disc(xy, 800, 1000, 150, s), 0.8, 0.0), "discrete"),
                       (lambda xy, s: np.full(len(xy), 0.03), "broad")]:
        xy, sec, rng = lattice(scale=scale, keep=keep)
        r, prof = measure(xy, sec, paint(rng, make(xy, scale)))
        assert r["kind"] == want, (scale, keep, want, r)
        base = domains.cell_spacing(*lattice()[:2])
        if keep == 1.0:
            assert prof.spacing_um == pytest.approx(base * scale, rel=0.01)
        else:
            assert prof.spacing_um > base


# --- layout ------------------------------------------------------------------------------

def test_mirrored_pair():
    xy, sec, rng = lattice()
    prob = np.where(disc(xy, 900, 1000, 120) | disc(xy, 2100, 1000, 120), 0.8, 0.0)
    r, _ = measure(xy, sec, paint(rng, prob), mirror="atlas", ml=ml_of(xy))
    lay = r["layout"]
    assert lay["status"] == "assessed" and lay["layout"] == "bilateral_pair"
    assert lay["mirror_offset_um"] < 20
    assert 0.8 < lay["left_right_ratio"] < 1.25
    assert lay["pair_midline_distance_um"] == pytest.approx(600, abs=20)


def test_off_mirror_pair_is_flagged():
    xy, sec, rng = lattice()
    prob = np.where(disc(xy, 900, 1000, 120) | disc(xy, 2500, 1000, 120), 0.8, 0.0)
    r, _ = measure(xy, sec, paint(rng, prob), mirror="atlas", ml=ml_of(xy))
    assert r["layout"]["layout"] == "bilateral_pair"
    assert r["layout"]["mirror_offset_um"] == pytest.approx(400, abs=20)


def test_midline_disc():
    xy, sec, rng = lattice()
    r, _ = measure(xy, sec, paint(rng, np.where(disc(xy, 1500, 1000, 150), 0.8, 0.0)), mirror="atlas", ml=ml_of(xy))
    assert r["layout"]["layout"] == "midline"


def test_two_patches_one_side_with_structures():
    xy, sec, rng = lattice()
    prob = np.where(disc(xy, 500, 600, 120) | disc(xy, 1000, 1500, 120), 0.8, 0.0)
    structure = np.where(xy[:, 1] < 1000, "A", "B").astype(object)
    r, _ = measure(xy, sec, paint(rng, prob), mirror="atlas", ml=ml_of(xy), structure=structure)
    assert r["layout"]["layout"] == "multi_patch"
    assert {(q["structure"], q["side"]) for q in r["atlas"]["patches"]} == {("A", "L"), ("B", "L")}
    assert all(q["purity"] > 0.95 for q in r["atlas"]["patches"])


def test_hemisection_is_not_called_unilateral():
    xy, sec, rng = lattice()
    keep = xy[:, 0] < MID
    xy, sec = xy[keep], sec[keep]
    r, _ = measure(xy, sec, paint(rng, np.where(disc(xy, 900, 1000, 120), 0.8, 0.0)), mirror="atlas", ml=ml_of(xy))
    assert r["kind"] == "discrete"
    assert r["layout"]["status"] == "not_assessable"


def test_broad_type_has_no_layout():
    xy, sec, rng = lattice()
    r, _ = measure(xy, sec, paint(rng, np.full(len(xy), 0.03)), mirror="atlas", ml=ml_of(xy))
    assert r["layout"]["status"] == "not_assessable"


def test_no_mirror_no_layout():
    xy, sec, rng = lattice()
    r, _ = measure(xy, sec, paint(rng, np.where(disc(xy, 1500, 1000, 150), 0.8, 0.0)))
    assert r["layout"] == {"status": "not_requested"}
    assert r["atlas"] is None


# --- profile -----------------------------------------------------------------------------

def test_profile_id_round_trip():
    p = domains.DomainProfile("d", "0" * 64, "cluster", 12.5, mirror="atlas")
    assert domains.DomainProfile.from_dict({**p.as_dict(), "profile_id": p.profile_id}) == p
    with pytest.raises(ValueError):
        domains.DomainProfile.from_dict({**p.as_dict(), "profile_id": "0" * 12})
    with pytest.raises(ValueError):
        domains.DomainProfile("d", "0" * 64, "cluster", 12.5, mirror="estimated")


def test_default_scale_reproduces_report_4_on_yao():
    s = domains.DomainProfile("d", "0" * 64, "cluster", 12.5).scale()
    assert (s["grid_um"], s["sigma_um"], s["far_um"]) == (10.0, 50.0, 200.0)


# --- the CLI, on the shared synthetic dataset -------------------------------------------

def test_cli_domains_output_matches_schema(data_root, write_spec, tmp_path, capsys):
    import json

    from cell_positions.cli import main
    from conftest import base_spec

    spec = write_spec(base_spec())
    out_h5ad = tmp_path / "synthetic.h5ad"
    assert main(["convert", str(spec), "-o", str(out_h5ad), "--data-root", str(data_root)]) == 0
    capsys.readouterr()
    out = tmp_path / "domains.json"
    code = main(["domains", str(out_h5ad), "--level", "cluster", "--all-types", "--mirror", "atlas",
                 "--n-null", "1", "--data-root", str(data_root), "-o", str(out)])
    summary = json.loads(capsys.readouterr().out)
    assert code == 0, summary
    text = out.read_text()
    assert "Infinity" not in text and "NaN" not in text
    doc = json.loads(text)
    assert schemas.errors("domain_profiles", doc) == []
    assert doc["layers"]["atlas"] is True
    assert len(doc["rows"]) == 6
    assert sum(summary["kinds"].values()) == 6


def test_cli_refuses_region_without_all_types(capsys):
    import json

    from cell_positions.cli import main

    code = main(["domains", "missing.h5ad", "--level", "cluster", "--type", "X", "--region", "TH"])
    out = json.loads(capsys.readouterr().out)
    assert code == 1 and "--all-types" in out["error"]
