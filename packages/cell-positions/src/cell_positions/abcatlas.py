"""Allen Brain Cell Atlas files: the release manifest, and downloads checked against it.

Files land under the data root at their S3 relative path, so the cache mirrors
the bucket (and matches the layout Allen's ``abc_atlas_access`` writes, so
either can fill it). Downloads go straight to S3 over HTTPS: the files are
public, and the release manifest already gives each one's URL, size and MD5,
which is all ``AbcProjectCache`` would have added.

A file already present at the right size is not downloaded again. A *mirror*
directory (another checkout's cache, laid out the same way) is linked from
instead of downloading, when its copy has the right size.
"""

from __future__ import annotations

import hashlib
import json
import os
import ssl
import urllib.request
from dataclasses import dataclass
from pathlib import Path

BUCKET = "https://allen-brain-cell-atlas.s3.us-west-2.amazonaws.com/"
CHUNK = 1 << 20


@dataclass(frozen=True)
class ReleaseFile:
    relative_path: str
    url: str
    size: int
    md5: str


class ReleaseManifest:
    def __init__(self, data: dict, path: str | None = None):
        self.version = data.get("version")
        self.path = path
        self.files: dict[str, ReleaseFile] = {}
        for entry in _walk(data.get("file_listing", {})):
            rel = entry["relative_path"]
            self.files[rel] = ReleaseFile(rel, entry.get("url") or BUCKET + rel,
                                          int(entry.get("size", -1)), entry.get("file_hash", ""))

    @classmethod
    def load(cls, path: Path | str) -> ReleaseManifest:
        return cls(json.loads(Path(path).read_text()), str(path))

    @classmethod
    def load_many(cls, paths: list[Path]) -> ReleaseManifest | None:
        """One lookup over several manifests; a file takes the first listing of it."""
        if not paths:
            return None
        merged = cls({}, ", ".join(str(p) for p in paths))
        for p in reversed(paths):
            merged.files.update(cls.load(p).files)
        return merged

    def get(self, relative_path: str) -> ReleaseFile | None:
        return self.files.get(relative_path)


def _walk(node):
    if isinstance(node, dict):
        if "relative_path" in node:
            yield node
        else:
            for v in node.values():
                yield from _walk(v)


def _ssl_context() -> ssl.SSLContext:
    """certifi's CA bundle: a uv-managed or Homebrew Python often has no system
    bundle, and urllib then fails every HTTPS download."""
    import certifi

    return ssl.create_default_context(cafile=certifi.where())


def md5sum(path: Path) -> str:
    h = hashlib.md5()
    with open(path, "rb") as f:
        while chunk := f.read(CHUNK):
            h.update(chunk)
    return h.hexdigest()


def fetch_one(rel: str, data_root: Path, manifest: ReleaseManifest | None,
              mirror: Path | None = None, verify: bool = False) -> dict:
    """Make ``data_root/rel`` present. Returns a status row for the CLI's JSON."""
    target = data_root / rel
    entry = manifest.get(rel) if manifest else None
    want = entry.size if entry else None
    row = {"path": rel, "size_expected": want, "md5_expected": entry.md5 if entry else None}

    def done(action: str) -> dict:
        row["action"] = action
        row["size"] = target.stat().st_size
        row["ok"] = want is None or row["size"] == want
        if verify and entry and entry.md5:
            row["md5"] = md5sum(target)
            row["ok"] = row["ok"] and row["md5"] == entry.md5
        return row

    if target.exists() and (want is None or target.stat().st_size == want):
        return done("present")
    if mirror is not None:
        src = mirror / rel
        if src.exists() and (want is None or src.stat().st_size == want):
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.is_symlink() or target.exists():
                target.unlink()
            target.symlink_to(src.resolve())
            return done("linked")
    url = entry.url if entry else BUCKET + rel
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + ".part")
    h = hashlib.md5()
    with urllib.request.urlopen(url, context=_ssl_context()) as resp, open(part, "wb") as out:
        while chunk := resp.read(CHUNK):
            out.write(chunk)
            h.update(chunk)
    os.replace(part, target)
    row["md5"] = h.hexdigest()
    done("downloaded")
    if entry and entry.md5:
        row["ok"] = row["ok"] and row["md5"] == entry.md5
    return row


def file_record(role: str, rel: str, data_root: Path, manifest: ReleaseManifest | None,
                release: str | None = None) -> dict:
    """One ``source_files`` entry for the output manifest."""
    entry = manifest.get(rel) if manifest else None
    size = (data_root / rel).stat().st_size
    return {
        "role": role,
        "path": rel,
        "release": release,
        "size": size,
        "md5": entry.md5 if entry else None,
        "size_matches_release": (size == entry.size) if entry else None,
    }
