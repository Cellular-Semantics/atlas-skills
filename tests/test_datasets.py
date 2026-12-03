"""The committed dataset records under datasets/: specs, manifests, QC reports.

No data is read: the ABC Atlas files are git-ignored. What is checked is that
each committed record is well formed, and that each manifest was written from
the spec beside it as it stands now (an edited spec with a stale manifest means
the conversion was not re-run).
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

cell_positions = pytest.importorskip("cell_positions")
from cell_positions import schemas  # noqa: E402
from cell_positions import spec as specmod  # noqa: E402

DATASETS = Path(__file__).resolve().parent.parent / "datasets"
SPECS = sorted(DATASETS.glob("*/spec.json"))


def test_there_are_datasets():
    assert SPECS, "no datasets/<id>/spec.json found"


@pytest.mark.parametrize("spec_path", SPECS, ids=[p.parent.name for p in SPECS])
def test_spec_is_runnable(spec_path):
    spec = json.loads(spec_path.read_text())
    assert specmod.problems(spec) == []
    assert spec["dataset"]["id"] == spec_path.parent.name


@pytest.mark.parametrize("spec_path", SPECS, ids=[p.parent.name for p in SPECS])
def test_manifest_matches_its_spec(spec_path):
    manifest_path = spec_path.parent / "manifest.json"
    assert manifest_path.exists(), "convert has not been run for this spec"
    manifest = json.loads(manifest_path.read_text())
    assert schemas.errors("manifest", manifest) == []
    assert manifest["spec_sha256"] == hashlib.sha256(spec_path.read_bytes()).hexdigest(), (
        "the spec changed after the manifest was written: re-run cell-positions convert")
    assert manifest["n_cells_output"] == manifest["n_cells_source"] - sum(
        f["n_removed"] for f in manifest["filters_applied"])


@pytest.mark.parametrize("spec_path", SPECS, ids=[p.parent.name for p in SPECS])
def test_qc_report_is_well_formed(spec_path):
    qc_path = spec_path.parent / "qc.json"
    assert qc_path.exists(), "cell-positions qc has not been run for this dataset"
    report = json.loads(qc_path.read_text())
    assert schemas.errors("qc_report", report) == []
    assert report["ok"] and report["complete"]
