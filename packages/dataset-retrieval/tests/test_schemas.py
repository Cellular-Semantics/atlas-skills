"""Schemas: every CLI output validates, a broken one is caught, and the record rules hold."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import httpx
import numpy as np
import pytest
import scipy.sparse as sp
from jsonschema import Draft202012Validator

from conftest import make_adata, read_text_fixture
from dataset_retrieval import cli, portals, record
from dataset_retrieval.common import Blocker
from dataset_retrieval.portals import abc, biostudies, cellxgene, geo, scp

RECORDS = Path(__file__).parent / "fixtures" / "records"


def run(capsys, *argv):
    code = cli.main(list(argv))
    return code, json.loads(capsys.readouterr().out)


def _json(name):
    return json.loads(read_text_fixture(name))


# --- the schemas themselves ----------------------------------------------------------


@pytest.mark.parametrize("name", record.NAMES)
def test_schemas_are_valid_2020_12(name):
    s = record.schema(name)
    Draft202012Validator.check_schema(s)
    assert s["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    assert s["$id"].endswith(f"/dataset-retrieval/{name}.schema.json")


def test_cli_schema_command_default_is_record(capsys):
    code = cli.main(["schema"])
    assert code == 0
    assert json.loads(capsys.readouterr().out) == record.schema("retrieval")


@pytest.mark.parametrize(
    "flag,name",
    [
        ("--listing", "listing"),
        ("--qc", "qc"),
        ("--preflight", "preflight"),
        ("--fetch", "fetch"),
        ("--load", "load"),
        ("--blocker", "blocker"),
        ("--record", "retrieval"),
    ],
)
def test_cli_schema_flags(capsys, flag, name):
    assert cli.main(["schema", flag]) == 0
    assert json.loads(capsys.readouterr().out) == record.schema(name)


def test_blocker_enum_covers_every_code_in_the_source():
    """Every code a `Blocker(...)` can raise is in the blocker schema (and so in the record)."""
    import ast

    src = Path(record.__file__).parent
    codes: set[str] = set()
    for f in src.rglob("*.py"):
        for n in ast.walk(ast.parse(f.read_text())):
            if isinstance(n, ast.Call) and getattr(n.func, "id", None) == "Blocker":
                assert isinstance(n.args[0], ast.Constant), f"non-literal code in {f.name}"
                codes.add(n.args[0].value)
    enum = set(record.schema("blocker")["properties"]["blocker"]["enum"])
    assert codes == enum
    rec_codes = set(
        record.schema("retrieval")["properties"]["blockers"]["items"]["properties"]["code"][
            "enum"
        ]
    )
    assert enum <= rec_codes
    assert {"manual", "login_required", "normalised_only", "ambiguous_choice"} <= rec_codes


def test_record_enums_agree_with_listing_and_qc():
    rec = record.schema("retrieval")["properties"]
    assert set(record.schema("listing")["properties"]["portal"]["enum"]) <= set(
        rec["portal"]["enum"]
    )
    qc = record.schema("qc")["$defs"]
    assert rec["qc"]["properties"]["kind"] == qc["Matrix"]["properties"]["kind"]
    assert rec["qc"]["properties"]["gene_id_type"] == qc["Var"]["properties"]["gene_id_type"]


# --- listings from the recorded portal responses -----------------------------------------


def _listings():
    yield (
        "geo-index",
        geo.list_geo(
            "GSE124847",
            httpx.Client(
                transport=httpx.MockTransport(
                    lambda r: (
                        httpx.Response(200, text=read_text_fixture("gse124847.html"))
                        if r.method == "GET"
                        else httpx.Response(200, headers={"content-length": "100"})
                    )
                )
            ),
        ),
    )
    yield "cellxgene", cellxgene.parse_collection(_json("cellxgene_collection.json"))
    versions = _json("cellxgene_dataset_versions.json")
    yield (
        "cellxgene-dataset",
        cellxgene.parse_dataset_versions(versions, versions[0]["dataset_id"]),
    )
    yield (
        "biostudies",
        biostudies.parse_files(
            "E-MTAB-12096", _json("biostudies_info.json"), _json("biostudies_files.json")
        ),
    )
    yield "scp", scp.parse_study("SCP795", _json("scp795.json"))
    files, prefixes, _ = abc.parse_listing(read_text_fixture("abc_objects.xml"))
    from dataset_retrieval.common import listing

    yield "abc", listing("abc:x/", "abc", "dataset", "https://x/", files, [], [], prefixes)
    yield "taxonomy", portals.list_files("CCN20230722")
    yield "nemo", portals.list_files("nemo:dat-abc123")
    yield "bil", portals.list_files("bil:abc")


@pytest.mark.parametrize("label,res", list(_listings()), ids=[x[0] for x in _listings()])
def test_listing_fixtures_validate(label, res):
    assert record.validate(json.loads(json.dumps(res)), "listing") == []


def test_listing_with_tar_members_validates():
    from test_portals import _geo_transport

    client = httpx.Client(
        transport=_geo_transport(
            read_text_fixture("gse280167_suppl.html"),
            read_text_fixture("gse280167_filelist.txt"),
        )
    )
    res = portals.list_files("GSE280167", client)
    assert any("archive" in f for f in res["files"])
    assert record.validate(res, "listing") == []


def test_listing_schema_catches_a_broken_output():
    res = portals.list_files("CCN20230722")
    assert record.validate(res, "listing") == []
    bad = copy.deepcopy(res)
    bad["portal"] = "geo_ftp"
    del bad["notes"]
    bad["files"] = [
        {
            "name": "x",
            "url": "u",
            "size_bytes": "big",
            "format": "pdf",
            "role_hint": "maybe",
            "surprise": 1,
        }
    ]
    problems = "\n".join(record.validate(bad, "listing"))
    for needle in ("portal", "notes", "size_bytes", "format", "role_hint", "surprise"):
        assert needle in problems


# --- every subcommand validates its own output ------------------------------------------


def test_cli_outputs_validate(capsys, tmp_path, mtx_genes2):
    h5 = tmp_path / "o.h5ad"
    a = make_adata(sp.csr_matrix(np.ones((5, 4), dtype=np.float32)))
    a.write_h5ad(tmp_path / "t.h5ad")
    out = run(capsys, "preflight", str(tmp_path / "t.h5ad"), "--workdir", str(tmp_path))[1]
    assert record.validate(out, "preflight") == []
    out = run(capsys, "list-files", "CCN20230722")[1]
    assert record.validate(out, "listing") == []
    out = run(capsys, "load", str(mtx_genes2), "--out", str(h5))[1]
    assert record.validate(out, "load") == []
    out = run(capsys, "qc", str(h5))[1]
    assert record.validate(out, "qc") == []


def test_cli_load_variants_validate(capsys, tmp_path, cnt):
    from conftest import barcodes, write_dense, write_mtx_bundle

    d1 = write_mtx_bundle(tmp_path / "a", cnt, prefix="GSM1_")
    d2 = write_mtx_bundle(tmp_path / "b", cnt, prefix="GSM2_")
    code, out = run(capsys, "load", str(d1), str(d2), "--out", str(tmp_path / "m.h5ad"))
    assert code == 0 and out["mode"] == "merge" and record.validate(out, "load") == []
    e1 = write_mtx_bundle(tmp_path / "e", cnt, prefix="")
    i1 = write_mtx_bundle(tmp_path / "i", cnt, prefix="")
    code, out = run(
        capsys, "load", str(e1), str(i1), "--sum", "--out", str(tmp_path / "s.h5ad")
    )
    assert code == 0 and out["mode"] == "sum" and record.validate(out, "load") == []
    csv = write_dense(tmp_path / "d.csv", cnt, True)
    meta = tmp_path / "meta.csv"
    meta.write_text("cell,type\n" + "\n".join(f"{b},t" for b in barcodes()) + "\n")
    code, out = run(
        capsys,
        "load",
        str(csv),
        "--genes-in",
        "rows",
        "--metadata",
        str(meta),
        "--metadata-key",
        "cell",
        "--out",
        str(tmp_path / "d.h5ad"),
    )
    assert code == 0 and out["metadata_join"] and record.validate(out, "load") == []


def test_cli_fetch_validates(capsys, tmp_path, monkeypatch):
    from dataset_retrieval import fetch as fetch_mod

    def make():
        return httpx.Client(
            transport=httpx.MockTransport(
                lambda r: httpx.Response(
                    200, headers={"content-length": "5"}, stream=httpx.ByteStream(b"hello")
                )
            )
        )

    monkeypatch.setattr(fetch_mod, "make_client", make)
    code, out = run(capsys, "fetch", "https://h/a.bin", "--out", str(tmp_path))
    assert code == 0 and record.validate(out, "fetch") == []


def test_cli_blockers_validate(capsys, tmp_path):
    for argv in (
        ["preflight", str(tmp_path / "nope.h5ad")],
        ["list-files", "zzz"],
        ["qc", str(tmp_path / "nope.h5ad")],
        ["load", str(tmp_path / "nope.h5ad"), "--out", str(tmp_path / "o.h5ad")],
    ):
        code, out = run(capsys, *argv)
        assert code == 2 and record.validate(out, "blocker") == []
    mat = tmp_path / "x.mat"
    mat.write_bytes(b"x")
    code, out = run(capsys, "load", str(mat), "--out", str(tmp_path / "o.h5ad"))
    assert code == 5 and record.validate(out, "blocker") == []


def test_cli_raises_rather_than_print_invalid_output(capsys, monkeypatch):
    monkeypatch.setattr(cli, "_run", lambda args: {"accession": "x", "portal": "geo"})
    with pytest.raises(record.OutputSchemaError):
        cli.main(["list-files", "GSE1"])
    assert capsys.readouterr().out == ""

    def boom(args):
        raise Blocker("made_up_code", "not a real blocker")

    monkeypatch.setattr(cli, "_run", boom)
    with pytest.raises(record.OutputSchemaError):
        cli.main(["qc", "x.h5ad"])
    assert capsys.readouterr().out == ""


def test_other_schemas_catch_broken_outputs():
    assert record.validate(
        {"url": "u", "path": "p", "size_bytes": 1, "sha256": "zz", "cached": False}, "fetch"
    )
    assert record.validate({"blocker": "confirm_size"}, "blocker")
    assert record.validate({"path": "p"}, "qc")
    assert record.validate({"out": "o"}, "load")
    assert record.validate({"path": "p", "method": "guess"}, "preflight")


# --- the retrieval record ---------------------------------------------------------------


def _rec(name):
    return json.loads((RECORDS / f"{name}.retrieval.json").read_text())


@pytest.mark.parametrize("name", ["loaded", "blocked", "needs_user"])
def test_valid_records(name, capsys):
    assert record.validate(_rec(name)) == []
    path = RECORDS / f"{name}.retrieval.json"
    assert cli.main(["validate", str(path)]) == 0
    assert json.loads(capsys.readouterr().out) == {"file": str(path), "valid": True}


@pytest.mark.parametrize(
    "name,needle",
    [
        ("invalid_loaded_no_qc", "'qc' is required for this status"),
        ("invalid_blocked_no_blockers", "blockers"),
        ("invalid_needs_user_no_questions", "'questions' is required for this status"),
        ("invalid_unknown_blocker_code", "gremlins"),
    ],
)
def test_invalid_records(name, needle, capsys):
    problems = record.validate(_rec(name))
    assert problems and needle in "\n".join(problems)
    path = RECORDS / f"{name}.retrieval.json"
    assert cli.main(["validate", str(path)]) == 2
    out = json.loads(capsys.readouterr().out)
    assert out["valid"] is False and out["file"] == str(path) and out["problems"] == problems


def test_validate_unreadable_and_not_json(capsys, tmp_path):
    code, out = run(capsys, "validate", str(tmp_path / "missing.retrieval.json"))
    assert code == 2 and out["valid"] is False
    bad = tmp_path / "x.retrieval.json"
    bad.write_text("{nope")
    code, out = run(capsys, "validate", str(bad))
    assert code == 2 and "not JSON" in out["problems"][0]


def test_record_cross_field_rules():
    base = _rec("loaded")
    assert record.validate({**base, "status": "maybe"})
    blocked = _rec("blocked")
    # output and qc are forbidden unless loaded
    assert record.validate({**blocked, "output": base["output"]})
    assert record.validate({**blocked, "qc": base["qc"]})
    needs = _rec("needs_user")
    assert record.validate({**needs, "output": base["output"]})
    assert record.validate({**needs, "questions": []})
    # questions only for needs_user
    assert record.validate({**base, "questions": ["which?"]})
    assert record.validate({**blocked, "questions": ["which?"]})
    # loaded needs a chosen file
    assert record.validate({**base, "chosen": []})
    # a loaded record may carry caveat blockers
    ok = {**base, "blockers": [{"code": "labels_absent", "detail": "no labels anywhere"}]}
    assert record.validate(ok) == []


def test_record_strictness():
    base = _rec("loaded")
    assert record.validate({**base, "extra": 1})
    assert record.validate({**base, "schema_version": "2"})
    assert record.validate({**base, "output": {**base["output"], "sha256": "short"}})
    bad = copy.deepcopy(base)
    bad["chosen"][0]["role"] = "labels_file"
    bad["chosen"][0]["surprise"] = 1
    problems = "\n".join(record.validate(bad))
    assert "chosen[0]" in problems
    no_reason = copy.deepcopy(base)
    no_reason["rejected"][0]["reason"] = ""
    assert record.validate(no_reason)
    assert record.validate([base])  # a record is an object, not an array
    for field in ("accession", "portal", "landing_url", "chosen", "rejected", "blockers"):
        missing = {k: v for k, v in base.items() if k != field}
        assert record.validate(missing), field
