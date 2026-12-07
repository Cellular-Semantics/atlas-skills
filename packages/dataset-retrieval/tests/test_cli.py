"""CLI surface: --version and the JSON each subcommand prints."""

from __future__ import annotations

import json

import httpx
import numpy as np
import pytest
import scipy.sparse as sp

from conftest import make_adata
from dataset_retrieval import __version__, cli, loaders, portals


def run(capsys, *argv):
    code = cli.main(list(argv))
    out = capsys.readouterr().out
    return code, json.loads(out)


def test_version(capsys):
    with pytest.raises(SystemExit) as e:
        cli.main(["--version"])
    assert e.value.code == 0
    assert __version__ in capsys.readouterr().out


def test_version_matches_pyproject():
    import tomllib
    from pathlib import Path

    data = tomllib.loads((Path(__file__).parents[1] / "pyproject.toml").read_text())
    assert data["project"]["version"] == __version__
    assert data["project"]["scripts"]["dataset-retrieval"] == "dataset_retrieval.cli:main"


def test_parser_has_all_subcommands():
    p = cli.build_parser()
    for sub in ("preflight", "list-files", "fetch", "load", "qc"):
        assert p.parse_args([sub, "x", *(["--out", "o"] if sub in ("fetch", "load") else [])])


def test_preflight_json(capsys, tmp_path):
    a = make_adata(sp.csr_matrix(np.ones((5, 4), dtype=np.float32)))
    p = tmp_path / "t.h5ad"
    a.write_h5ad(p)
    code, out = run(capsys, "preflight", str(p), "--workdir", str(tmp_path))
    assert code == 0
    assert set(out) == {
        "path",
        "method",
        "n_cells",
        "n_genes",
        "est_memory_gb",
        "available_memory_gb",
        "fits_memory",
        "free_disk_gb",
        "file_size_gb",
        "notes",
    }
    assert out["n_cells"] == 5


def test_preflight_unreadable_exit_2(capsys, tmp_path):
    code, out = run(capsys, "preflight", str(tmp_path / "nope.h5ad"))
    assert code == 2 and out["blocker"] == "unreadable_input"


def test_list_files_json(capsys, monkeypatch):
    code, out = run(capsys, "list-files", "CCN20230722")
    assert code == 0 and out["kind"] == "taxonomy_reference"
    assert set(out) == {
        "accession",
        "portal",
        "kind",
        "landing_url",
        "files",
        "directories",
        "blockers",
        "notes",
    }


def test_list_files_unrecognised(capsys):
    code, out = run(capsys, "list-files", "zzz")
    assert code == 2 and out["blocker"] == "unrecognised_identifier"


def test_list_files_network_blocker(capsys, monkeypatch):
    orig = portals.make_client
    monkeypatch.setattr(
        portals,
        "make_client",
        lambda: httpx.Client(
            transport=httpx.MockTransport(
                lambda r: (_ for _ in ()).throw(httpx.ConnectError("x"))
            )
        ),
    )
    code, out = run(capsys, "list-files", "GSE1")
    assert code == 6 and out["blocker"] == "network_error"
    monkeypatch.setattr(portals, "make_client", orig)


def test_fetch_confirm_size_exit_3(capsys, tmp_path, monkeypatch):
    from dataset_retrieval import fetch as fetch_mod

    def make():
        return httpx.Client(
            transport=httpx.MockTransport(
                lambda r: httpx.Response(
                    200,
                    headers={"content-length": "5000"},
                    stream=httpx.ByteStream(b"x" * 5000),
                )
            )
        )

    monkeypatch.setattr(fetch_mod, "make_client", make)
    code, out = run(
        capsys, "fetch", "https://h/a.bin", "--out", str(tmp_path), "--max-bytes", "10"
    )
    assert code == 3 and out["blocker"] == "confirm_size" and out["size_bytes"] == 5000
    code, out = run(
        capsys, "fetch", "https://h/a.bin", "--out", str(tmp_path), "--max-bytes", "10", "--yes"
    )
    assert code == 0 and set(out) >= {"url", "path", "size_bytes", "sha256"}


def test_load_and_qc_json(capsys, tmp_path, mtx_genes2):
    out_path = tmp_path / "o.h5ad"
    code, out = run(capsys, "load", str(mtx_genes2), "--out", str(out_path))
    assert code == 0
    assert set(out) >= {"out", "n_cells", "n_genes", "format", "inputs", "notes"}
    code, q = run(capsys, "qc", str(out_path))
    assert code == 0
    assert set(q) >= {
        "n_cells",
        "n_genes",
        "X",
        "raw_X",
        "var",
        "obs_columns",
        "usable_counts",
        "warnings",
    }
    assert q["usable_counts"] == "X"


def test_load_blockers_exit_codes(capsys, tmp_path, monkeypatch):
    rds = tmp_path / "x.rds"
    rds.write_bytes(b"x")
    monkeypatch.setattr(loaders.shutil, "which", lambda n: None)
    code, out = run(capsys, "load", str(rds), "--out", str(tmp_path / "o.h5ad"))
    assert code == 4 and out["blocker"] == "r_unavailable"
    mat = tmp_path / "x.mat"
    mat.write_bytes(b"x")
    code, out = run(capsys, "load", str(mat), "--out", str(tmp_path / "o.h5ad"))
    assert code == 5 and out["blocker"] == "unsupported_format" and out["detected"] == "mat"


def test_qc_missing_file_exit_2(capsys, tmp_path):
    code, out = run(capsys, "qc", str(tmp_path / "x.h5ad"))
    assert code == 2 and out["blocker"] == "unreadable_input"
