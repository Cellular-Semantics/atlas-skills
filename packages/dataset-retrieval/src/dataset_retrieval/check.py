"""``dataset-retrieval check``: what a retrieval record claims, against what was listed and loaded.

The schema (:mod:`dataset_retrieval.record`) fixes a record's shape and its per-status
rules. This checks what no schema can:

1. **provenance**: every file the record names (``chosen[].name``, ``rejected[].name``)
   is in a listing ``list-files`` printed in this environment for that accession, exactly,
   and a chosen ``url`` is the listed one. ``list-files`` logs every successful listing;
   a file name that never came out of one was written from memory.
2. **consistency** with the listing and within the record: a ``counts`` file needs
   ``qc.kind`` counts and ``usable_counts``; a taxonomy reference or a login-walled file
   is not a loaded dataset.
3. **output**: the h5ad the record describes, when it is on disk, is run through ``qc``
   and its shape, matrix kind, usable counts and gene id type must be the record's; its
   sha256 too, when the record gives one.

Problems come back one per line as ``<code>: <detail>``, naming the field. A check that
cannot run (no h5ad on disk, one too large to hash) is *unchecked*, said loudly and not a
problem: a checker that blocks on a missing file gets switched off.

The log is ``$DATASET_RETRIEVAL_CACHE/listings.jsonl`` (default
``~/.cache/dataset-retrieval``), one JSON object per line. Only successful listings are
logged, and a failure to write the log never breaks ``list-files``.
"""

from __future__ import annotations

import hashlib
import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from . import record

LOG_NAME = "listings.jsonl"
#: Above this, hashing is minutes of disk reads inside a hook: unchecked instead.
MAX_HASH_BYTES = 4 * 1024**3
_BLOCKED_STATUSES = ("blocked", "needs_user")


def cache_dir() -> Path:
    override = os.environ.get("DATASET_RETRIEVAL_CACHE", "").strip()
    return Path(override) if override else Path.home() / ".cache" / "dataset-retrieval"


# -- The listing log -------------------------------------------------------------------


def log_listing(listing: dict, *, directory: Path | None = None) -> None:
    """Append a validated ``list-files`` result to the log. Never raises on I/O."""
    entry = {
        "logged_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "accession": listing["accession"],
        "portal": listing["portal"],
        "kind": listing["kind"],
        "files": [
            {k: f[k] for k in ("name", "url", "archive", "blocker", "role_hint") if k in f}
            for f in listing["files"]
        ],
        "blockers": listing["blockers"],
    }
    try:
        path = (directory or cache_dir()) / LOG_NAME
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, sort_keys=True) + "\n")
    except OSError:
        pass


def logged_listings(accession: str, *, directory: Path | None = None) -> list[dict]:
    """Every logged listing of ``accession`` (case-insensitive). Bad lines are skipped."""
    path = (directory or cache_dir()) / LOG_NAME
    out: list[dict] = []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return out
    want = accession.casefold()
    for line in lines:
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(entry, dict) and str(entry.get("accession", "")).casefold() == want:
            out.append(entry)
    return out


# -- The check -------------------------------------------------------------------------


def _schema_problems(data: Any) -> list[str]:
    out = []
    for line in record.validate(data, "retrieval"):
        if line.startswith("blockers: must not be empty") and data.get("status") == "blocked":
            line = (
                "blockers: a blocked record needs at least one blocker; add the entry "
                "(`code` and `detail`, `file` if one file) for what stopped the load"
            )
        out.append(f"schema: {line}")
    return out


def _provenance(data: dict, listings: list[dict], problems: list[str]) -> None:
    acc = data["accession"]
    if not listings:
        problems.append(
            f"never_listed: accession {acc!r} has no logged `list-files` output here. "
            "Run `dataset-retrieval list-files` on it and take the files from its output"
        )
        return
    listed: dict[str, list[dict]] = {}
    for listing in listings:
        for f in listing.get("files", []):
            listed.setdefault(f["name"], []).append(f)
    folded: dict[str, str] = {}
    for name in listed:
        folded.setdefault(name.casefold(), name)

    def unlisted(field: str, name: str) -> bool:
        if name in listed:
            return False
        real = folded.get(name.casefold())
        hint = (
            f"; the listed name is {real!r}, exact case"
            if real
            else "; it is not in any listing of this accession"
        )
        problems.append(f"unlisted_file: {field} {name!r}{hint}")
        return True

    for i, c in enumerate(data["chosen"]):
        if unlisted(f"chosen[{i}].name", c["name"]):
            continue
        urls = {f.get("url") for f in listed[c["name"]]}
        if c["url"] is not None and c["url"] not in urls:
            problems.append(
                f"url_mismatch: chosen[{i}].url {c['url']!r} is not the listed url of "
                f"{c['name']!r} ({', '.join(sorted(map(repr, urls)))}); copy it from "
                "`list-files`, or null"
            )
    for i, r in enumerate(data["rejected"]):
        unlisted(f"rejected[{i}].name", r["name"])


def _listing_consistency(data: dict, listings: list[dict], problems: list[str]) -> None:
    status = data["status"]
    if status not in _BLOCKED_STATUSES and any(
        listing.get("kind") == "taxonomy_reference" for listing in listings
    ):
        problems.append(
            f"taxonomy_loaded: status {status!r}, but the listing of {data['accession']!r} is "
            "a taxonomy_reference, not a dataset; report it as blocked (taxonomy_reference)"
        )
    if status != "loaded":
        return
    walled: list[str] = []
    for i, c in enumerate(data["chosen"]):
        for listing in listings:
            for f in listing.get("files", []):
                if f["name"] == c["name"] and f.get("blocker") == "login_required":
                    walled.append(f"chosen[{i}] {c['name']!r} is login_required in the listing")
    for listing in listings:
        for b in listing.get("blockers", []):
            walled.append(f"the listing carries blocker {b.get('code')!r}")
    for why in dict.fromkeys(walled):
        problems.append(
            f"ignored_listing_blocker: status 'loaded' but {why}; a file behind a login "
            "or a manual step was not downloaded here. Report it as blocked; if the user "
            "downloaded the files and gave you local paths, the record's portal is 'local'"
        )


def _record_consistency(data: dict, problems: list[str]) -> None:
    if data["status"] != "loaded":
        return
    counts = [i for i, c in enumerate(data["chosen"]) if c["role"] == "counts"]
    qc = data["qc"]
    if counts and (qc["kind"] != "counts" or qc["usable_counts"] is None):
        problems.append(
            f"counts_claim_mismatch: chosen[{counts[0]}] has role 'counts' but qc.kind is "
            f"{qc['kind']!r} and qc.usable_counts is {qc['usable_counts']!r}; a counts "
            "choice needs a counts matrix. Copy qc from the `qc` output, and report "
            "normalised-only data as such"
        )


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _output(data: dict, base: Path, problems: list[str], unchecked: list[str]) -> None:
    out = data["output"]
    path = Path(out["h5ad"])
    if not path.is_absolute():
        path = base / path
    if not path.is_file():
        unchecked.append(f"output.h5ad {path} is not on disk; its shape and qc are unchecked")
        return
    from .common import Blocker
    from .qc import qc_h5ad

    try:
        rep = qc_h5ad(path)
    except Blocker as b:
        problems.append(
            f"output_mismatch: output.h5ad {path} cannot be read by qc: {b.message}"
        )
        return

    def differ(field: str, claimed: Any, actual: Any) -> None:
        if claimed != actual:
            problems.append(
                f"output_mismatch: {field} is {claimed!r} in the record, {actual!r} in "
                f"{path.name}. Copy it from `qc` on the file"
            )

    differ("output.n_cells", out["n_cells"], rep["n_cells"])
    differ("output.n_genes", out["n_genes"], rep["n_genes"])
    qc = data["qc"]
    used = qc["matrix_used"]
    matrix = rep["X"] if used == "X" else rep["raw_X"]
    if matrix is None:
        problems.append(
            f"output_mismatch: qc.matrix_used is {used!r} in the record, but {path.name} "
            f"has no {used}"
        )
    else:
        differ("qc.kind", qc["kind"], matrix["kind"])
        genes = rep["var"] if used == "X" else (rep["raw_var"] or rep["var"])
        differ("qc.gene_id_type", qc["gene_id_type"], genes["gene_id_type"])
    differ("qc.usable_counts", qc["usable_counts"], rep["usable_counts"])
    if out.get("sha256"):
        size = path.stat().st_size
        if size > MAX_HASH_BYTES:
            unchecked.append(f"output.sha256: {path.name} is over 4 GiB; the hash is unchecked")
        else:
            differ("output.sha256", out["sha256"], _sha256(path))


def check(
    data: Any,
    *,
    base_dir: Path,
    provenance: bool = True,
    output: bool = True,
    directory: Path | None = None,
) -> tuple[list[str], list[str]]:
    """``(problems, unchecked)``. Schema problems come first and stop the check: a record
    of the wrong shape cannot be compared with anything."""
    problems = _schema_problems(data)
    if problems:
        return problems, []
    unchecked: list[str] = []
    _record_consistency(data, problems)
    if provenance and data["portal"] != "local":
        listings = logged_listings(data["accession"], directory=directory)
        _provenance(data, listings, problems)
        _listing_consistency(data, listings, problems)
    if output and data["status"] == "loaded":
        _output(data, base_dir, problems, unchecked)
    return problems, unchecked
