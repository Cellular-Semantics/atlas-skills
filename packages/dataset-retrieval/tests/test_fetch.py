"""fetch: size gate, caching, sha256, streamed writes (httpx.MockTransport)."""

from __future__ import annotations

import hashlib
from pathlib import Path

import httpx
import pytest

from dataset_retrieval.common import Blocker
from dataset_retrieval.fetch import fetch, filename_for

BODY = b"hello single cell" * 1000


def _client(body=BODY, with_length=True, head_status=200, log=None):
    def handler(request: httpx.Request) -> httpx.Response:
        if log is not None:
            log.append(request.method)
        if request.method == "HEAD":
            headers = {"content-length": str(len(body))} if with_length else {}
            return httpx.Response(head_status, headers=headers)
        return httpx.Response(200, stream=httpx.ByteStream(body))

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_fetch_writes_file_and_sha(tmp_path):
    r = fetch("https://h/x/data.tsv.gz", tmp_path, client=_client())
    assert r["size_bytes"] == len(BODY) and r["cached"] is False
    assert r["sha256"] == hashlib.sha256(BODY).hexdigest()
    assert (tmp_path / "data.tsv.gz").read_bytes() == BODY
    assert not list(tmp_path.glob("*.part"))


def test_cached_when_size_matches(tmp_path):
    (tmp_path / "data.bin").write_bytes(BODY)
    log: list[str] = []
    r = fetch("https://h/data.bin", tmp_path, client=_client(log=log))
    assert r["cached"] is True and log == ["HEAD"]
    assert r["sha256"] == hashlib.sha256(BODY).hexdigest()


def test_size_mismatch_redownloads(tmp_path):
    (tmp_path / "data.bin").write_bytes(b"short")
    r = fetch("https://h/data.bin", tmp_path, client=_client())
    assert r["cached"] is False and (tmp_path / "data.bin").read_bytes() == BODY


def test_over_max_bytes_needs_confirmation(tmp_path):
    with pytest.raises(Blocker) as e:
        fetch("https://h/big.bin", tmp_path, max_bytes=100, client=_client())
    assert e.value.code == "confirm_size" and e.value.exit_code == 3
    assert e.value.extra["size_bytes"] == len(BODY)
    assert not (tmp_path / "big.bin").exists()


def test_yes_overrides_gate(tmp_path):
    r = fetch("https://h/big.bin", tmp_path, max_bytes=100, yes=True, client=_client())
    assert r["size_bytes"] == len(BODY)


def test_unknown_size_needs_confirmation(tmp_path):
    with pytest.raises(Blocker) as e:
        fetch("https://h/x.bin", tmp_path, client=_client(with_length=False))
    assert e.value.code == "confirm_size" and e.value.extra["size_bytes"] is None
    r = fetch("https://h/x.bin", tmp_path, yes=True, client=_client(with_length=False))
    assert r["size_bytes"] == len(BODY)


def test_http_error_blocks(tmp_path):
    with pytest.raises(Blocker) as e:
        fetch("https://h/x.bin", tmp_path, client=_client(head_status=404))
    assert e.value.code == "network_error"


@pytest.mark.parametrize(
    "url",
    [
        "https://example.org/data/..%2F..%2F..%2Fhome%2Fuser%2F.bashrc",
        "https://example.org/data/%2Fetc%2Fcron.d%2Fjob",
        "https://example.org/data/..",
        "https://example.org/data/..%5C..%5Cevil",
    ],
)
def test_encoded_separators_cannot_leave_the_output_dir(tmp_path, url):
    name = filename_for(url)
    assert "/" not in name and "\\" not in name and name not in ("", ".", "..")
    out = tmp_path / "out"
    res = fetch(url, out, client=_client())
    assert Path(res["path"]).parent == out.resolve()
    assert [p.name for p in tmp_path.iterdir()] == ["out"]
