"""Spec → h5ad → validate, on the synthetic dataset, and the errors the validator must catch."""

from __future__ import annotations

import json

import anndata as ad
import numpy as np
import pandas as pd
import pytest

from cell_positions import schemas
from cell_positions.cli import main
from cell_positions.convert import ConversionError, convert
from cell_positions.mutants import MUTANTS, mutate
from cell_positions.spec import SpecError
from cell_positions.validate import qc, validate
from conftest import N_CELLS, base_spec, joined_spec


def statuses(report: dict) -> dict[str, str]:
    return {c["id"]: c["status"] for c in report["checks"]}


@pytest.fixture
def converted(data_root, write_spec, tmp_path):
    spec_path = write_spec(base_spec())
    out = tmp_path / "out.h5ad"
    convert(spec_path, data_root, out, spec_path.parent / "manifest.json")
    return out


def test_convert_layout(converted, data_root):
    a = ad.read_h5ad(converted)
    src = pd.read_csv(data_root / "cells.csv", dtype={"cell_label": str})
    assert a.n_obs == N_CELLS and a.n_vars == 0 and a.X is None
    assert a.obs.index.name == "cell_id"
    # 39-digit IDs survive exactly, in source order.
    assert list(a.obs.index) == list(src["cell_label"])
    assert list(a.obs.columns[:4]) == ["cell_set_accession", "specimen_id", "section_id", "instance_id"]
    assert isinstance(a.obs["section_id"].dtype, pd.CategoricalDtype)
    # Accession from the alias, not the alias read as a number.
    first = src.iloc[0]
    assert a.obs["cell_set_accession"].iloc[0] == f"TX_CLUS_{107 - first['cluster_alias']:04d}"
    np.testing.assert_allclose(a.obsm["spatial"][:, 0], src["x_section"] * 1000)
    np.testing.assert_allclose(a.obsm["spatial_ccf"][:, 0], src["x_ccf"] * 1000)
    np.testing.assert_allclose(a.obs["section_z_um"], src["z_section"] * 1000)
    assert a.obs.groupby("section_id", observed=True)["instance_id"].apply(lambda s: list(s) == list(range(len(s)))).all()
    assert a.uns["spatialdata_attrs"]["region_key"] == "section_id"
    assert set(a.uns["spatialdata_attrs"]["region"]) == set(a.obs["section_id"])
    assert "qc_pass" in a.obs
    m = json.loads(a.uns["manifest"])
    assert schemas.errors("manifest", m) == []
    assert m["n_cells_output"] == N_CELLS and m["ccf"]["parcellation_index_source"] == "source"


def test_manifest_written_beside_spec(converted, tmp_path):
    m = json.loads((tmp_path / "datasets/synthetic/manifest.json").read_text())
    assert m["dataset"]["id"] == "synthetic"
    assert m["spec_sha256"]


def test_good_output_validates_clean(converted, data_root):
    report = validate(converted, data_root)
    assert report["ok"] and report["complete"], [c for c in report["checks"] if c["status"] != "pass"]


def test_joined_source_with_permuted_axes(data_root, write_spec, tmp_path):
    spec_path = write_spec(joined_spec())
    out = tmp_path / "joined.h5ad"
    m = convert(spec_path, data_root, out)
    a = ad.read_h5ad(out)
    src = pd.read_csv(data_root / "cells.csv", dtype={"cell_label": str}).set_index("cell_label")
    has = a.obs["has_ccf"].to_numpy()
    assert m["ccf_missing"] == int((~has).sum()) > 0
    assert m["n_cells_joined_missing"]["ccf"] == m["ccf_missing"]
    assert np.isnan(a.obsm["spatial_ccf"][~has]).all()
    np.testing.assert_allclose(a.obsm["spatial_ccf"][has, 0], src.loc[a.obs.index[has], "x_ccf"] * 1000)
    assert validate(out, data_root)["ok"]


def test_computed_parcellation_index(data_root, write_spec, tmp_path):
    spec = base_spec()
    del spec["parcellation_index"]
    out = tmp_path / "computed.h5ad"
    m = convert(write_spec(spec), data_root, out)
    assert m["ccf"]["parcellation_index_source"] == "computed"
    src = pd.read_csv(data_root / "cells.csv")
    assert (ad.read_h5ad(out).obs["parcellation_index"].to_numpy() == src["parcellation_index"].to_numpy()).all()
    s = statuses(validate(out, data_root))
    assert s["ccf.roundtrip"] == "unchecked" and s["ccf.painted"] == "pass"


def test_filter_recorded(data_root, write_spec, tmp_path):
    spec = base_spec()
    spec["filters"] = [{"source": "cells", "column": "qc_pass", "op": "eq", "value": True, "reason": "test"}]
    m = convert(write_spec(spec), data_root, tmp_path / "f.h5ad")
    src = pd.read_csv(data_root / "cells.csv")
    assert m["filters_applied"][0]["n_removed"] == int((~src["qc_pass"]).sum())
    assert m["n_cells_output"] == int(src["qc_pass"].sum())
    assert validate(tmp_path / "f.h5ad", data_root)["ok"]


def test_cross_check_disagreement_fails(data_root, write_spec, tmp_path):
    src = pd.read_csv(data_root / "cells.csv", dtype={"cell_label": str})
    src.loc[0, "cluster"] = "0003 Cluster_3" if src.loc[0, "cluster_alias"] != 104 else "0001 Cluster_1"
    src.to_csv(data_root / "cells.csv", index=False)
    with pytest.raises(ConversionError, match="cross-check failed for 1 cells"):
        convert(write_spec(base_spec()), data_root, tmp_path / "x.h5ad")


def test_duplicate_cell_id_fails(data_root, write_spec, tmp_path):
    src = pd.read_csv(data_root / "cells.csv", dtype={"cell_label": str})
    src.loc[1, "cell_label"] = src.loc[0, "cell_label"]
    src.to_csv(data_root / "cells.csv", index=False)
    with pytest.raises(ConversionError, match="not unique"):
        convert(write_spec(base_spec()), data_root, tmp_path / "x.h5ad")


def test_unresolved_assumption_blocks(data_root, write_spec, tmp_path):
    spec = base_spec()
    spec["assumptions"].append({"about": "units", "statement": "mm or µm?", "evidence": "unknown", "status": "unresolved"})
    with pytest.raises(SpecError, match="unresolved"):
        convert(write_spec(spec), data_root, tmp_path / "x.h5ad")
    assert not (tmp_path / "x.h5ad").exists()


def test_qc_self_recovery(converted, data_root):
    report, rows = qc(converted, data_root, level="cluster", voxel_um=100, min_cells=200)
    check = report["checks"][0]
    assert check["status"] == "pass" and check["value"] >= 0.95
    assert check["details"]["n_types"] == 6 and len(rows) == 12


# --- the validator's error classes -------------------------------------------------
#
# Each mutant is one way a conversion goes wrong without the file looking wrong.
# The validator must fail it on the named check. Unmutated, every check passes
# (test_good_output_validates_clean), so a failure here is a catch, not noise.

VALIDATOR_MUTANTS = [m for m in MUTANTS if m.catcher != "qc.self_recovery"]


@pytest.mark.parametrize("mutant", VALIDATOR_MUTANTS, ids=[m.name for m in VALIDATOR_MUTANTS])
def test_validator_catches(converted, data_root, tmp_path, mutant):
    bad = tmp_path / "mutant.h5ad"
    mutate(ad.read_h5ad(converted), mutant).write_h5ad(bad)
    report = validate(bad, data_root)
    assert not report["ok"]
    assert statuses(report).get(mutant.catcher) == "fail", report["checks"]


def test_qc_catches_valid_labels_on_wrong_cells(converted, data_root, tmp_path):
    (mutant,) = [m for m in MUTANTS if m.catcher == "qc.self_recovery"]
    bad = tmp_path / "shuffled.h5ad"
    mutate(ad.read_h5ad(converted), mutant).write_h5ad(bad)
    # The validator cannot see it: every label is still a valid accession.
    assert validate(bad, data_root)["ok"]
    report, _ = qc(bad, data_root, level="cluster", voxel_um=100, min_cells=200)
    assert report["checks"][0]["status"] == "warn"


def test_cli_contract(data_root, write_spec, tmp_path, capsys):
    with pytest.raises(SystemExit) as e:
        main(["--version"])
    assert e.value.code == 0
    spec_path = write_spec(base_spec())
    assert main(["check-spec", str(spec_path)]) == 0
    capsys.readouterr()
    # An open assumption is a legitimate saved state: reported, not failed, but not convertible.
    open_q = base_spec()
    open_q["assumptions"][0]["status"] = "unresolved"
    open_path = write_spec(open_q, "open.json")
    assert main(["check-spec", str(open_path)]) == 0
    res = json.loads(capsys.readouterr().out)
    assert res["unresolved"] and res["convertible"] is False
    assert main(["convert", str(open_path), "--data-root", str(data_root), "-o", str(tmp_path / "no.h5ad")]) == 2
    assert not (tmp_path / "no.h5ad").exists()
    bad = base_spec()
    bad["spatial"]["unit"] = "cm"
    assert main(["check-spec", str(write_spec(bad, "bad.json"))]) == 2
    # A data error convert did not name itself still comes back as JSON, exit 2.
    wrong_level = base_spec()
    wrong_level["accession"]["level"] = "no-such-level"
    capsys.readouterr()
    assert main(["convert", str(write_spec(wrong_level, "lvl.json")), "--data-root", str(data_root),
                 "-o", str(tmp_path / "lvl.h5ad")]) == 2
    assert "no-such-level" in json.loads(capsys.readouterr().out)["error"]
    out = tmp_path / "cli.h5ad"
    assert main(["convert", str(spec_path), "--data-root", str(data_root), "-o", str(out)]) == 0
    assert json.loads(capsys.readouterr().out)["n_cells_output"] == N_CELLS
    assert main(["validate", str(out), "--data-root", str(data_root)]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True
    assert main(["schema", "manifest"]) == 0


def test_missing_section_is_refused_not_written_as_nan(data_root, write_spec, tmp_path):
    src = pd.read_csv(data_root / "cells.csv", dtype={"cell_label": str})
    src.loc[3, "brain_section_label"] = None
    src.to_csv(data_root / "cells.csv", index=False)
    with pytest.raises(ConversionError, match="1 cells have no section_id"):
        convert(write_spec(base_spec()), data_root, tmp_path / "x.h5ad")


def test_string_filter_meets_the_column_as_written(data_root, write_spec, tmp_path):
    src = pd.read_csv(data_root / "cells.csv", dtype={"cell_label": str})
    src["batch"] = ["0423" if i % 2 else "0007" for i in range(len(src))]
    src.to_csv(data_root / "cells.csv", index=False)
    spec = base_spec()
    spec["filters"] = [{"source": "cells", "column": "batch", "op": "ne", "value": "0423"},
                       {"source": "cells", "column": "qc_pass", "op": "eq", "value": True}]
    spec["extra_obs"].append({"source": "cells", "column": "batch", "name": "batch"})
    m = convert(write_spec(spec), data_root, tmp_path / "f.h5ad")
    assert m["filters_applied"][0]["n_removed"] == len(src) // 2
    a = ad.read_h5ad(tmp_path / "f.h5ad")
    assert set(a.obs["batch"]) == {"0007"}
    # qc_pass was read as text for its filter and comes back as a bool.
    assert a.obs["qc_pass"].dtype == bool
