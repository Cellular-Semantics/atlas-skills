"""The output works unmodified in squidpy and SpatialData. Needs the [interop] extra."""

from __future__ import annotations

import pytest

from cell_positions.convert import convert
from cell_positions.interop import interop_checks
from conftest import base_spec

pytestmark = pytest.mark.interop


def test_squidpy_and_spatialdata_take_the_output(data_root, write_spec, tmp_path):
    pytest.importorskip("squidpy")
    pytest.importorskip("spatialdata")
    out = tmp_path / "out.h5ad"
    convert(write_spec(base_spec()), data_root, out)
    checks = {c["id"]: c for c in interop_checks(out)}
    assert checks["interop.squidpy"]["status"] == "pass", checks["interop.squidpy"]
    assert checks["interop.spatialdata"]["status"] == "pass", checks["interop.spatialdata"]
