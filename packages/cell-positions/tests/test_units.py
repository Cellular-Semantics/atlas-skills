"""The pieces: volume lookup, taxonomy routes, the coordinate probe, the spec rules."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from cell_positions import spec as specmod
from cell_positions.ccf import AnnotationVolume, hemisphere_coverage
from cell_positions.probe import probe_coords
from cell_positions.sampling import sample_csv
from cell_positions.taxonomy import Taxonomy
from conftest import RES, base_spec, label_volume


@pytest.fixture
def volume():
    return AnnotationVolume(label_volume(), RES)


def test_lookup_rounds_to_nearest_voxel(volume):
    # 5 * 25 + 12 = 137 µm is voxel 5 by rounding; floor would say 5 too, 138 rounds to 6.
    got = volume.lookup(np.array([[10 * RES + 12, 5 * RES, 5 * RES], [10 * RES + 13, 5 * RES, 5 * RES]]))
    assert got.tolist() == [label_volume()[10, 5, 5], label_volume()[11, 5, 5]]


def test_lookup_out_of_bounds_and_nan(volume):
    got = volume.lookup(np.array([[-100.0, 0, 0], [0, 0, 40 * RES], [np.nan, 1, 1]]))
    assert got.tolist() == [-1, -1, -1]


def test_hemisphere_one_side_with_spillover():
    ml = np.r_[np.full(95, 3000.0), np.full(5, 5800.0)]
    assert hemisphere_coverage(ml)["hemispheres"] == "below_midline"
    assert hemisphere_coverage(np.r_[ml, np.full(100, 8000.0)])["hemispheres"] == "both"


def test_taxonomy_routes_agree_and_alias_is_not_the_number(data_root):
    tax = Taxonomy.from_files(data_root / "taxonomy/membership.csv", data_root / "taxonomy/terms.csv")
    by_alias = tax.map(pd.Series(["106", "105.0", " 101"]), "alias_membership", "cluster")
    by_prefix = tax.map(pd.Series(["0001 Cluster_1", "0002 Cluster_2", "0006 Cluster_6"]), "label_prefix", "cluster")
    by_name = tax.map(pd.Series(["0001 Cluster_1", "0002 Cluster_2", "0006 Cluster_6"]), "label_name", "cluster")
    assert list(by_alias) == list(by_prefix) == list(by_name) == ["TX_CLUS_0001", "TX_CLUS_0002", "TX_CLUS_0006"]
    # Taking the alias as the cluster number is the trap: alias 6 is no cluster at all here.
    assert tax.map(pd.Series(["6"]), "alias_membership", "cluster")[0] is None
    assert tax.ancestor("TX_CLUS_0004", "supertype") == "TX_SUPT_0002"
    assert tax.ancestor("TX_CLUS_0004", "nonsense") is None


def test_probe_finds_axis_order_and_units(data_root, volume):
    df = pd.read_csv(data_root / "ccf.csv")
    res = probe_coords(df, ["a", "b", "c"], volume, "parcellation_index")
    assert res["verdict"] == "clear"
    assert res["best"]["columns_as_ap_dv_ml"] == ["c", "b", "a"]
    assert res["best"]["unit"] == "mm"
    assert res["best"]["agreement"] == 1.0


def test_probe_painted_only_is_never_clear(data_root, volume):
    df = pd.read_csv(data_root / "ccf.csv")
    res = probe_coords(df, ["a", "b", "c"], volume)
    assert res["verdict"] in {"plausible", "ambiguous"}


def test_probe_section_coordinates_do_not_fit(data_root, volume):
    df = pd.read_csv(data_root / "cells.csv")
    res = probe_coords(df, ["x_section", "y_section", "z_section"], volume, "parcellation_index")
    assert res["verdict"] == "no_fit"


def test_sample_csv_large_file_path(tmp_path, monkeypatch):
    import cell_positions.sampling as sampling

    p = tmp_path / "big.csv"
    pd.DataFrame({"i": range(5000), "s": ["x" * 20] * 5000}).to_csv(p, index=False)
    monkeypatch.setattr(sampling, "SMALL_BYTES", 10)
    df = sample_csv(p, 300, seed=1)
    assert 250 <= len(df) <= 300
    assert df["i"].is_unique
    # Spread across the file, not the first rows.
    assert df["i"].max() > 4800 and df["i"].min() < 200


def test_spec_valid(data_root):
    assert specmod.problems(base_spec()) == []


@pytest.mark.parametrize("mutate, expect", [
    (lambda s: s["assumptions"].append({"about": "axis_order", "statement": "x is AP?", "evidence": "name", "status": "unresolved"}),
     "unresolved"),
    (lambda s: s.setdefault("filters", []).append({"source": "cells", "column": "supertype", "op": "ne", "value": "x"}),
     "cell-type column"),
    (lambda s: s.setdefault("filters", []).append({"source": "cells", "column": "cluster_alias", "op": "gt", "value": 3}),
     "cell-type column"),
    (lambda s: s.pop("ccf"), "ccf: required"),
    (lambda s: s["extra_obs"].append({"source": "cells", "column": "score", "name": "section_id"}), "standard obs column"),
    (lambda s: s["spatial"].update(unit="cm"), "spatial/unit"),
    (lambda s: s["spatial_ccf"]["columns"].pop(), "spatial_ccf/columns"),
    (lambda s: s["cell_id"].update(source="nope"), "not in sources"),
])
def test_spec_problems(mutate, expect):
    s = base_spec()
    mutate(s)
    found = specmod.problems(s)
    assert any(expect in p for p in found), found


def test_notna_filter_on_label_column_allowed():
    s = base_spec()
    s["filters"] = [{"source": "cells", "column": "cluster", "op": "notna"}]
    assert specmod.problems(s) == []


def test_column_problems_names_the_invented_column(data_root):
    s = base_spec()
    s["spatial"]["columns"] = ["x_section", "y_sectoin"]
    found, unchecked = specmod.column_problems(s, data_root)
    assert len(found) == 1 and "'y_sectoin'" in found[0] and unchecked == []
    s["sources"]["cells"]["path"] = "missing.csv"
    found, unchecked = specmod.column_problems(s, data_root)
    assert found == [] and len(unchecked) == 1
