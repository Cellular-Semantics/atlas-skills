"""Portal parsers and the dispatcher, offline against recorded responses."""

from __future__ import annotations

import json

import httpx
import pytest

from conftest import read_text_fixture
from dataset_retrieval import common
from dataset_retrieval.common import Blocker
from dataset_retrieval.portals import abc, biostudies, cellxgene, geo, identify, list_files, scp


def _json(name):
    return json.loads(read_text_fixture(name))


# --- format and role heuristics -------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "fmt"),
    [
        ("x.h5ad", "h5ad"),
        ("x.h5ad.gz", "h5ad"),
        ("filtered_feature_bc_matrix.h5", "10x_h5"),
        ("allen.h5", "hdf5"),
        ("m.mtx.gz", "mtx"),
        ("GSM1_barcodes.tsv.gz", "barcodes"),
        ("GSM1_features.tsv.gz", "features"),
        ("GSM1_genes.tsv", "features"),
        ("a.loom", "loom"),
        ("a.RDS", "rds"),
        ("a.csv.gz", "csv"),
        ("a_counts.tsv.gz", "tsv"),
        ("a.txt.gz", "txt_table"),
        ("GSE1_RAW.tar", "tar"),
        ("x.tar.gz", "tar"),
        ("x.mat", "mat"),
        ("x.xlsx", "xlsx"),
        ("x.bigwig", "other"),
    ],
)
def test_infer_format(name, fmt):
    assert common.infer_format(name) == fmt


@pytest.mark.parametrize(
    ("name", "role"),
    [
        ("GSE1_OLM_gene_counts.tsv.gz", "counts"),
        ("GSE1_OLM_normalized_gene_counts.tsv.gz", "normalised"),
        ("GSE1_TPM.TRN.tsv.gz", "normalised"),
        ("x_fpkm.csv", "normalised"),
        ("WMB-10Xv3-CB-log2.h5ad", "normalised"),
        ("WMB-10Xv3-CB-raw.h5ad", "counts"),
        ("cell_metadata.csv", "metadata"),
        ("cluster_annotation.csv", "metadata"),
        ("sample_info.txt", "metadata"),
        ("visium_spatial.tsv", "spatial"),
        ("run1_ST_counts.tsv", "spatial"),
        ("sample_R1.fastq.gz", "raw_reads"),
        ("aligned.bam", "raw_reads"),
        ("README.txt", "readme"),
        ("GSE1_RAW.tar", "archive"),
        ("matrix.mtx.gz", "counts"),
        ("something.h5ad", None),
    ],
)
def test_infer_role(name, role):
    assert common.infer_role(name) == role


# --- GEO ---------------------------------------------------------------------------------


def test_geo_suppl_url():
    assert geo.suppl_url("GSE124847") == (
        "https://ftp.ncbi.nlm.nih.gov/geo/series/GSE124nnn/GSE124847/suppl/"
    )
    assert geo.suppl_url("GSE280167").endswith("GSE280nnn/GSE280167/suppl/")
    assert geo.suppl_url("GSE1234").endswith("GSE1nnn/GSE1234/suppl/")
    assert geo.suppl_url("GSE123").endswith("GSEnnn/GSE123/suppl/")


def test_geo_parse_index_gse124847():
    base = geo.suppl_url("GSE124847")
    files = geo.parse_index(read_text_fixture("gse124847.html"), base)
    assert [f["name"] for f in files] == [
        "GSE124847_OLM_ENS_counts.tsv.gz",
        "GSE124847_OLM_gene_counts.tsv.gz",
        "GSE124847_OLM_normalized_gene_counts.tsv.gz",
    ]
    assert files[0]["url"] == base + "GSE124847_OLM_ENS_counts.tsv.gz"
    assert files[0]["size_bytes"] == 849 * 1024
    assert files[2]["size_bytes"] == int(2.9 * 1024**2)


def test_geo_parse_index_gse145273_sizes():
    files = geo.parse_index(read_text_fixture("gse145273.html"), "http://x/")
    assert files[0]["name"] == "GSE145273_TPM.TRN.tsv.gz"
    assert files[0]["size_bytes"] == 28 * 1024**2
    assert len(files) == 3  # parent directory and the footer link are skipped


def test_geo_parse_size():
    assert geo.parse_size("4.5G") == int(4.5 * 1024**3)
    assert geo.parse_size("-") is None
    assert geo.parse_size("512") == 512


def test_geo_filelist_members():
    text = read_text_fixture("gse280167_filelist.txt")
    members = geo.parse_filelist(text, "GSE280167_RAW.tar", "http://x/GSE280167_RAW.tar")
    names = [m["name"] for m in members]
    assert "GSM8590675_VV_F1_matrix.mtx.gz" in names
    m = next(m for m in members if m["name"].endswith("_matrix.mtx.gz"))
    assert m["size_bytes"] == 39337754 and m["format"] == "mtx" and m["role_hint"] == "counts"
    assert m["archive"] == "GSE280167_RAW.tar" and m["url"].endswith("_RAW.tar")
    assert all(n != "GSE280167_RAW.tar" for n in names)  # the Archive row is not a member


TWO_TARS = (
    "#Archive/File\tName\tTime\tSize\tType\n"
    "Archive\tGSE1_RAW.tar\t01/01/2025 00:00:00\t100\tTAR\n"
    "File\tGSM1_matrix.mtx.gz\t01/01/2025 00:00:00\t10\tMTX\n"
    "Archive\tGSE1_other.tar\t01/01/2025 00:00:00\t200\tTAR\n"
    "File\tGSM2_barcodes.tsv.gz\t01/01/2025 00:00:00\t20\tTSV\n"
)


def test_geo_filelist_assigns_members_to_their_own_archive():
    a = geo.parse_filelist(TWO_TARS, "GSE1_RAW.tar", "http://x/GSE1_RAW.tar")
    b = geo.parse_filelist(TWO_TARS, "GSE1_other.tar", "http://x/GSE1_other.tar")
    assert [m["name"] for m in a] == ["GSM1_matrix.mtx.gz"]
    assert [m["name"] for m in b] == ["GSM2_barcodes.tsv.gz"]
    assert all(m["archive"] == "GSE1_other.tar" for m in b)
    assert geo.parse_filelist(TWO_TARS, "GSE1_absent.tar", "http://x/a.tar") == []


def _geo_transport(listing_html, filelist=None):
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.endswith("/suppl/"):
            return httpx.Response(200, text=listing_html)
        if url.endswith("filelist.txt"):
            return httpx.Response(200, text=filelist) if filelist else httpx.Response(404)
        return httpx.Response(200, headers={"content-length": "1234"})

    return httpx.MockTransport(handler)


def test_geo_list_with_tar_members():
    client = httpx.Client(
        transport=_geo_transport(
            read_text_fixture("gse280167_suppl.html"),
            read_text_fixture("gse280167_filelist.txt"),
        )
    )
    res = list_files("GSE280167", client)
    assert res["portal"] == "geo" and res["kind"] == "dataset"
    assert res["landing_url"].endswith("acc=GSE280167")
    tar = next(f for f in res["files"] if f["format"] == "tar")
    assert tar["role_hint"] == "archive"
    members = [f for f in res["files"] if f.get("archive")]
    assert members and all(m["archive"] == tar["name"] for m in members)
    assert not any(f["name"] == "filelist.txt" for f in res["files"])


def test_geo_list_exact_sizes_from_head():
    client = httpx.Client(transport=_geo_transport(read_text_fixture("gse124847.html")))
    res = list_files("GSE124847", client)
    assert [f["size_bytes"] for f in res["files"]] == [1234, 1234, 1234]
    assert res["files"][0]["role_hint"] == "counts"
    assert res["files"][2]["role_hint"] == "normalised"


def test_geo_missing_series_blocks():
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(404)))
    with pytest.raises(Blocker) as e:
        list_files("GSE999999999", client)
    assert e.value.code == "not_found"


# --- CELLxGENE -------------------------------------------------------------------------


def test_cellxgene_parse_collection():
    res = cellxgene.parse_collection(_json("cellxgene_collection.json"))
    assert res["portal"] == "cellxgene" and res["landing_url"].startswith("https://cellxgene")
    f = res["files"][0]
    assert f["format"] == "h5ad" and f["size_bytes"] > 0 and f["url"].endswith(".h5ad")
    assert f["dataset_title"] and f["cell_count"] > 0 and f["dataset_id"]


def test_cellxgene_parse_dataset_versions_takes_latest():
    versions = _json("cellxgene_dataset_versions.json")
    res = cellxgene.parse_dataset_versions(versions, versions[0]["dataset_id"])
    latest = max(versions, key=lambda v: v["published_at"])
    assert {f["url"] for f in res["files"]} == {a["url"] for a in latest["assets"]}


def test_cellxgene_identifier_forms():
    u = "af893e86-8e9f-41f1-a474-ef05359b1fb7"
    assert cellxgene.parse_identifier(f"https://cellxgene.cziscience.com/collections/{u}") == (
        "collection",
        u,
    )
    assert cellxgene.parse_identifier(f"https://cellxgene.cziscience.com/e/{u}.cxg/") == (
        "dataset",
        u,
    )
    assert cellxgene.parse_identifier(u) == ("unknown", u)


def test_cellxgene_bare_id_falls_back_to_dataset():
    u = "ed419b4e-db9b-40f1-8593-68fdf8dfb076"
    versions = _json("cellxgene_dataset_versions.json")

    def handler(request):
        p = request.url.path
        if p.endswith(f"/collections/{u}"):
            return httpx.Response(403, json={"title": "Forbidden"})
        if p.endswith(f"/datasets/{u}/versions"):
            return httpx.Response(200, json=versions)
        return httpx.Response(404)

    res = list_files(u, httpx.Client(transport=httpx.MockTransport(handler)))
    assert res["portal"] == "cellxgene" and res["files"]


def test_cellxgene_unknown_id():
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(404)))
    with pytest.raises(Blocker) as e:
        list_files("af893e86-8e9f-41f1-a474-ef05359b1fb7", client)
    assert e.value.code == "not_found"


# --- BioStudies --------------------------------------------------------------------------


def test_biostudies_parse():
    res = biostudies.parse_files(
        "E-MTAB-12096", _json("biostudies_info.json"), _json("biostudies_files.json")
    )
    assert res["portal"] == "biostudies"
    f = res["files"][0]
    assert f["name"] == "45_2_matrix.mtx" and f["format"] == "mtx" and f["size_bytes"] > 1e6
    assert f["url"] == (
        "https://ftp.ebi.ac.uk/biostudies/fire/E-MTAB-/096/E-MTAB-12096/Files/45_2_matrix.mtx"
    )
    assert any(f["format"] == "barcodes" for f in res["files"])


def test_biostudies_dispatch():
    info, files = _json("biostudies_info.json"), _json("biostudies_files.json")

    def handler(request):
        if request.url.path.endswith("/info"):
            return httpx.Response(200, json=info)
        off = int(request.url.params["offset"])
        return httpx.Response(200, json={"items": files["items"][off:]})

    res = list_files("E-MTAB-12096", httpx.Client(transport=httpx.MockTransport(handler)))
    assert res["accession"] == "E-MTAB-12096" and len(res["files"]) == len(files["items"])


# --- SCP ----------------------------------------------------------------------------------


def test_scp_parse_marks_login_required():
    res = scp.parse_study("SCP795", _json("scp795.json"))
    assert res["portal"] == "scp" and res["landing_url"].endswith("/study/SCP795")
    assert res["files"] and all(f["blocker"] == "login_required" for f in res["files"])
    assert res["blockers"][0]["code"] == "login_required"
    rds = next(f for f in res["files"] if f["format"] == "rds")
    assert rds["size_bytes"] > 1e6
    # a name without extension takes the extension from bucket_location
    assert any(f["name"].endswith(".tsv") for f in res["files"])
    assert any("cell_count" in n for n in res["notes"])


# --- ABC -----------------------------------------------------------------------------------


def test_abc_parse_objects_and_prefixes():
    files, prefixes, token = abc.parse_listing(read_text_fixture("abc_objects.xml"))
    assert token is None and prefixes == []
    assert files[0]["name"] == "WMB-10Xv3-CB-log2.h5ad"
    assert files[0]["format"] == "h5ad" and files[0]["role_hint"] == "normalised"
    assert files[1]["role_hint"] == "counts" and files[1]["size_bytes"] > 1e9
    assert files[0]["url"].startswith(abc.BUCKET_URL + "expression_matrices/WMB-10Xv3/")
    _, prefixes, _ = abc.parse_listing(read_text_fixture("abc_prefixes.xml"))
    assert prefixes[0] == "expression_matrices/ASAP-PMDBS-10X/"


def test_abc_listing_follows_pagination():
    page1 = (
        '<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
        "<IsTruncated>true</IsTruncated><NextContinuationToken>T</NextContinuationToken>"
        "<Contents><Key>p/a.h5ad</Key><Size>5</Size></Contents></ListBucketResult>"
    )
    page2 = (
        '<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
        "<IsTruncated>false</IsTruncated>"
        "<Contents><Key>p/b.h5ad</Key><Size>6</Size></Contents></ListBucketResult>"
    )

    def handler(request):
        return httpx.Response(
            200, text=page2 if "continuation-token" in str(request.url) else page1
        )

    res = abc.list_prefix("p/", httpx.Client(transport=httpx.MockTransport(handler)))
    assert [f["name"] for f in res["files"]] == ["a.h5ad", "b.h5ad"]


# --- dispatcher --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "portal", "ref"),
    [
        ("GSE124847", "geo", "GSE124847"),
        ("gse124847", "geo", "GSE124847"),
        ("https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE145273", "geo", "GSE145273"),
        ("E-MTAB-12096", "biostudies", "E-MTAB-12096"),
        (
            "https://www.ebi.ac.uk/biostudies/arrayexpress/studies/E-MTAB-12096",
            "biostudies",
            "E-MTAB-12096",
        ),
        ("SCP795", "scp", "SCP795"),
        (
            "https://singlecell.broadinstitute.org/single_cell/study/SCP795/atlas#study-summary",
            "scp",
            "SCP795",
        ),
        ("CCN20230722", "abc_taxonomy", "CCN20230722"),
        ("abc:expression_matrices/", "abc", "expression_matrices/"),
        ("s3://allen-brain-cell-atlas/metadata/", "abc", "metadata/"),
        (
            "https://allen-brain-cell-atlas.s3.us-west-2.amazonaws.com/metadata/",
            "abc_url",
            None,
        ),
        (
            "https://cellxgene.cziscience.com/collections/af893e86-8e9f-41f1-a474-ef05359b1fb7",
            "cellxgene",
            None,
        ),
        ("af893e86-8e9f-41f1-a474-ef05359b1fb7", "cellxgene", None),
        ("nemo:dat-abc123", "nemo", None),
        ("dat-abc123", "nemo", None),
        ("https://assets.nemoarchive.org/dat-abc123", "nemo", None),
        ("bil:abc-def", "bil", None),
        ("https://example.org/data/x.h5ad", "url", None),
    ],
)
def test_identify(text, portal, ref):
    got = identify(text)
    assert got is not None and got.portal == portal
    if ref:
        assert got.ref == ref


def test_identify_rejects_nonsense():
    assert identify("not an id") is None
    assert identify("CCN2023") is None  # too short for a taxonomy id
    with pytest.raises(Blocker) as e:
        list_files("not an id")
    assert e.value.code == "unrecognised_identifier"


def test_taxonomy_reference_is_not_a_dataset():
    res = list_files("CCN20230722")
    assert res["kind"] == "taxonomy_reference" and res["files"] == []
    assert res["portal"] == "abc" and res["accession"] == "CCN20230722"


def test_nemo_and_bil_are_manual():
    n = list_files("nemo:dat-abc123")
    assert n["blockers"][0]["code"] == "manual" and "dat-abc123" in n["landing_url"]
    assert n["files"] == []
    assert list_files("bil:xyz")["blockers"][0]["code"] == "manual"


def test_plain_url_head_size():
    def handler(request):
        assert request.method == "HEAD"
        return httpx.Response(200, headers={"content-length": "999"})

    res = list_files(
        "https://example.org/d/a%20b.h5ad", httpx.Client(transport=httpx.MockTransport(handler))
    )
    f = res["files"][0]
    assert f["name"] == "a b.h5ad" and f["size_bytes"] == 999 and f["format"] == "h5ad"


def test_network_error_is_a_blocker():
    def handler(request):
        raise httpx.ConnectError("boom")

    with pytest.raises(Blocker) as e:
        list_files("GSE124847", httpx.Client(transport=httpx.MockTransport(handler)))
    assert e.value.code == "network_error" and e.value.exit_code == 6


@pytest.mark.live
def test_live_geo_gse124847():
    res = list_files("GSE124847")
    names = [f["name"] for f in res["files"]]
    assert "GSE124847_OLM_gene_counts.tsv.gz" in names
    assert all(f["size_bytes"] for f in res["files"])


@pytest.mark.live
def test_live_cellxgene_dataset():
    res = list_files("ed419b4e-db9b-40f1-8593-68fdf8dfb076")
    assert res["portal"] == "cellxgene"
    h5ad = [f for f in res["files"] if f["format"] == "h5ad"]
    assert h5ad and h5ad[0]["size_bytes"] > 0 and h5ad[0]["cell_count"] > 0


def test_biostudies_pagination():
    info = _json("biostudies_info.json")
    items = _json("biostudies_files.json")["items"]
    seen = []

    def handler(request):
        if request.url.path.endswith("/info"):
            return httpx.Response(200, json=info)
        off = int(request.url.params["offset"])
        seen.append(off)
        page = items[off : off + 4]
        return httpx.Response(
            200,
            json={
                "items": page,
                "pagination": {"offset": off, "limit": 4, "total": len(items)},
            },
        )

    res = list_files("E-MTAB-12096", httpx.Client(transport=httpx.MockTransport(handler)))
    assert len(res["files"]) == len(items) and seen == [0, 4]
