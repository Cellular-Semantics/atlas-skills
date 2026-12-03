"""Does the output work, unmodified, in the tools it is shaped for?

squidpy: ``spatial_neighbors(adata, library_key="section_id")`` builds a graph
per section. SpatialData: the table parses as a ``TableModel`` and sits in a
``SpatialData`` object, then survives a zarr write and read. Both libraries are
large and optional (the ``[interop]`` extra); without them these checks are
unchecked, not passed.
"""

from __future__ import annotations

import contextlib
import sys
import tempfile
from pathlib import Path

import anndata as ad


def _check(cid, status, message):
    return {"id": cid, "status": status, "message": message}


def interop_checks(path: Path) -> list[dict]:
    # squidpy and spatialdata log to stdout, which is the CLI's JSON channel.
    with contextlib.redirect_stdout(sys.stderr):
        return _interop_checks(path)


def _interop_checks(path: Path) -> list[dict]:
    out = []
    try:
        import squidpy as sq
    except ImportError:
        out.append(_check("interop.squidpy", "unchecked", "squidpy not installed (pip install 'cell-positions[interop]')"))
    else:
        adata = ad.read_h5ad(path)
        try:
            sq.gr.spatial_neighbors(adata, library_key="section_id", coord_type="generic", n_neighs=6)
            n = adata.obsp["spatial_connectivities"].nnz
            out.append(_check("interop.squidpy", "pass", f"spatial_neighbors(library_key='section_id') built {n} edges"))
        except Exception as exc:
            out.append(_check("interop.squidpy", "fail", f"spatial_neighbors failed: {type(exc).__name__}: {exc}"))
    try:
        import spatialdata as sd
        from spatialdata.models import TableModel
    except ImportError:
        out.append(_check("interop.spatialdata", "unchecked", "spatialdata not installed (pip install 'cell-positions[interop]')"))
        return out
    adata = ad.read_h5ad(path)
    try:
        # No region arguments: the table must parse from the uns the converter wrote.
        table = TableModel.parse(adata)
        sdata = sd.SpatialData(tables={"cells": table})
        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp) / "roundtrip.zarr"
            sdata.write(store)
            back = sd.read_zarr(store)
            n = back.tables["cells"].n_obs
        ok = n == adata.n_obs
        out.append(_check("interop.spatialdata", "pass" if ok else "fail",
                          f"TableModel.parse, SpatialData write and read: {n} of {adata.n_obs} cells back"))
    except Exception as exc:
        out.append(_check("interop.spatialdata", "fail", f"{type(exc).__name__}: {exc}"))
    return out
