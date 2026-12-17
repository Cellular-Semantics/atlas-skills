"""Build the remote-h5ad-obs gold: each source's true obs, computed from a full download.

For each entry in sources.json: download the whole file once (hashing it as it
streams), read obs with `anndata`, which is not the reader under test, record
the truth (see ../obs_canon.py) and the file's encoding, then delete the
file. Peak disk is one file.

Run in its own environment, so the truth does not share code with h5ad-obs:

    uv run --no-project --with anndata==0.12.19 --with pandas==2.3.3 \\
        python evals/remote-h5ad-obs/gold/build_gold.py [--only ID ...] [--force]

Writes gold/obs/<id>.json per source and gold/PROVENANCE.json. A source
already in obs/ is skipped unless --force; one that fails is recorded with its
error, and the rest go on.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import ssl
import sys
import tempfile
import time
import urllib.request
from importlib.metadata import version
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import anndata  # noqa: E402
import h5py  # noqa: E402
import pandas as pd  # noqa: E402
from obs_canon import CANON_VERSION, frame_truth  # noqa: E402

try:  # macOS python.org builds do not read the keychain
    import certifi
    CTX = ssl.create_default_context(cafile=certifi.where())
except ImportError:
    CTX = ssl.create_default_context()

OBS = HERE / "obs"
CHUNK = 8 << 20


def head(url: str) -> dict:
    req = urllib.request.Request(url, method="HEAD")
    with urllib.request.urlopen(req, context=CTX, timeout=60) as r:
        h = r.headers
        return {"status": r.status, "bytes": int(h.get("content-length") or 0),
                "accept_ranges": h.get("accept-ranges"), "etag": h.get("etag"),
                "last_modified": h.get("last-modified")}


def download(url: str, dest: Path) -> tuple[int, str, float]:
    sha, n, t0 = hashlib.sha256(), 0, time.time()
    with urllib.request.urlopen(url, context=CTX, timeout=120) as r, open(dest, "wb") as f:
        while block := r.read(CHUNK):
            sha.update(block)
            f.write(block)
            n += len(block)
    return n, sha.hexdigest(), time.time() - t0


def _attr(node, key):
    v = node.attrs.get(key)
    if isinstance(v, bytes):
        v = v.decode()
    return None if v is None else str(v)


def encoding(path: Path) -> dict:
    """How the file is laid out, from h5py: what the benchmark is stratified by."""
    with h5py.File(path, "r") as h5:
        obs = h5["obs"]
        index = _attr(obs, "_index")
        kinds: dict[str, int] = {}
        for name, node in obs.items():
            if name == index:
                continue
            if isinstance(node, h5py.Group):
                k = _attr(node, "encoding-type") or "group:" + ",".join(sorted(node))
            else:
                k = _attr(node, "encoding-type") or f"dataset:{node.dtype.kind}"
            kinds[k] = kinds.get(k, 0) + 1
        return {"root": {"encoding_type": _attr(h5, "encoding-type"),
                         "encoding_version": _attr(h5, "encoding-version")},
                "obs": {"encoding_type": _attr(obs, "encoding-type"),
                        "encoding_version": _attr(obs, "encoding-version"),
                        "index_key": index,
                        "legacy_categories": "__categories" in obs},
                "column_encodings": dict(sorted(kinds.items()))}


def _listed(obs) -> list[str]:
    return [c.decode() if isinstance(c, bytes) else str(c) for c in obs.attrs.get("column-order", [])]


def unlisted(path: Path) -> tuple[list[str], dict]:
    """Columns stored in obs but missing from its ``column-order``, with their truth.

    anndata reads only the listed columns, so these never reach its obs. The
    reader writes them (``column-order`` can lag the contents), so the runner
    needs their truth too. Decoded here with h5py alone: categorical groups and
    plain datasets, the two forms seen. Anything else gets no truth and is
    scored as unverified.
    """
    with h5py.File(path, "r") as h5:
        obs = h5["obs"]
        skip = {_attr(obs, "_index"), "__categories", *_listed(obs)}
        names = [k for k in obs if k not in skip]
        cols = {}
        for name in names:
            node = obs[name]
            if isinstance(node, h5py.Group) and {"categories", "codes"} <= set(node):
                cats = [c.decode() if isinstance(c, bytes) else c for c in node["categories"][:]]
                cols[name] = pd.Categorical.from_codes(node["codes"][:], categories=cats)
            elif isinstance(node, h5py.Dataset) and node.dtype.kind != "V":
                vals = node[:]
                cols[name] = [v.decode() if isinstance(v, bytes) else v for v in vals]
        if not cols:
            return names, {}
        return names, frame_truth(pd.DataFrame(cols))["column_truth"]


def build_one(src: dict, workdir: Path) -> dict:
    out = {"id": src["id"], "host": src["host"], "url": src["url"]}
    hd = head(src["url"])
    out["head"] = hd
    path = workdir / "file.h5ad"
    try:
        n, sha, secs = download(src["url"], path)
        if hd["bytes"] and n != hd["bytes"]:
            raise OSError(f"downloaded {n} bytes, HEAD said {hd['bytes']}")
        out["file"] = {"bytes": n, "sha256": sha, "download_seconds": round(secs, 1)}
        out["encoding"] = encoding(path)
        out["encoding"]["unlisted_columns"], out["unlisted_truth"] = unlisted(path)
        ad = anndata.read_h5ad(path, backed="r")
        try:
            obs = ad.obs
            out["index_name"] = obs.index.name
            out["truth"] = frame_truth(obs)
        finally:
            ad.file.close()
    finally:
        path.unlink(missing_ok=True)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--only", nargs="*", help="source ids to (re)build")
    ap.add_argument("--force", action="store_true", help="rebuild sources already in obs/")
    ap.add_argument("--workdir", help="where each file is downloaded (default: a temp dir)")
    a = ap.parse_args(argv)

    sources = json.loads((HERE / "sources.json").read_text())["sources"]
    if a.only:
        sources = [s for s in sources if s["id"] in set(a.only)]
    OBS.mkdir(exist_ok=True)
    workdir = Path(a.workdir or tempfile.mkdtemp(prefix="h5ad-gold-"))
    failed = 0
    for i, src in enumerate(sources, 1):
        dest = OBS / f"{src['id']}.json"
        if dest.exists() and not a.force:
            print(f"[{i}/{len(sources)}] {src['id']}: already built", flush=True)
            continue
        print(f"[{i}/{len(sources)}] {src['id']} ({src['bytes'] / 1e6:.0f} MB, {src['host']})",
              end=" ", flush=True)
        try:
            rec = build_one(src, workdir)
            t = rec["truth"]
            print(f"ok: {t['n_obs']} cells, {len(t['columns'])} columns", flush=True)
        except Exception as e:  # recorded, not fatal: one bad host must not stop the build
            failed += 1
            rec = {"id": src["id"], "host": src["host"], "url": src["url"],
                   "error": f"{type(e).__name__}: {e}"}
            print(f"FAILED: {rec['error']}", flush=True)
        rec["built"] = dt.date.today().isoformat()
        dest.write_text(json.dumps(rec, indent=1, ensure_ascii=False) + "\n")

    built = sorted(OBS.glob("*.json"))
    prov = HERE / "PROVENANCE.json"
    notes = json.loads(prov.read_text()).get("notes", []) if prov.exists() else []
    prov.write_text(json.dumps({
        "what": "True obs of each source in sources.json, read with anndata from a full download.",
        "built_by": f"build_gold.py; anndata {version('anndata')}, pandas {version('pandas')}, "
                    f"h5py {version('h5py')}",
        "canon_version": CANON_VERSION,
        "n_sources": len(built),
        "n_failed": sum("error" in json.loads(p.read_text()) for p in built),
        "notes": notes,
    }, indent=1) + "\n")
    os.rmdir(workdir) if not a.workdir and not any(workdir.iterdir()) else None
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
