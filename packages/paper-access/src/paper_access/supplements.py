"""A paper's supplementary material: what files it has, and what arrived.

Retrieval only. Nothing here reads what a supplement *says* — no spreadsheet is
opened, no prose extracted, no relevance judged. A retrieved file is an opaque
blob with a label on it.

What is recorded is what the publisher already told us: the filename, the media
type, the size, the archive's own member table, and any description the authors
wrote. That last one is a machine fact and not annotation, provided two rules
hold, and they are enforced here rather than left to good intentions:

* A description is **harvested verbatim** from one named source, never composed,
  paraphrased or merged. Where two sources disagree the article XML wins and the
  other is noted.
* A file whose job is to **describe** the bundle may be read; a data file may
  not. That distinction is the whole boundary of this phase, so the recognition
  test is one function — :func:`looks_like_manifest` — with its own tests,
  rather than a condition spread across the fetchers.

Two outcomes exist here that the paper waterfall has no need of. ``listed``
means the file is known to exist and its bytes were not fetched, which is worth
recording on its own: it is the difference between "eleven supplements nobody
could get" and "this paper appears to have none". ``deferred`` means a fetch was
declined — so far only on size — and nothing was learnt about whether it could
have succeeded. Neither may be read as "unavailable".
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .ids import now

#: Extensions we will name a media type for. A guess about the container, never
#: about the contents.
MEDIA_TYPES = {
    ".xlsx": "xlsx", ".xls": "xls", ".csv": "csv", ".tsv": "tsv", ".txt": "txt",
    ".pdf": "pdf", ".docx": "docx", ".doc": "doc", ".zip": "zip", ".gz": "gz",
    ".tar": "tar", ".json": "json", ".xml": "xml", ".html": "html",
    ".png": "png", ".jpg": "jpg", ".jpeg": "jpg", ".tif": "tif", ".tiff": "tif",
    ".gif": "gif", ".bmp": "bmp", ".webp": "webp",
    ".eps": "eps", ".svg": "svg", ".mp4": "mp4", ".mov": "mov", ".avi": "avi",
    ".mkv": "mkv", ".wmv": "wmv", ".m4v": "m4v",
    ".h5ad": "h5ad", ".h5": "h5", ".rds": "rds", ".mtx": "mtx",
}

#: Not wanted, at any size. Size is a poor proxy for "do I want this": a 226 MB
#: video was fetched while 46 small tables were refused, which is the wrong way
#: round on both counts. So the policy is about what a file *is*, and the byte
#: limit below is only a backstop against something unforeseen.
#:
#: One set, applied identically on every route. Three divergent caps — 80 MB per
#: member, 512 MB for tabular members, 2 GB per download — meant the same file
#: was wanted or not depending on how it happened to arrive.
SKIP_MEDIA = {
    # Figures: a stream of axis labels and panel tags, not evidence. `gif` is
    # here because an author-manuscript bundle is mostly figure GIFs, and a
    # media type absent from the table above is skipped by nothing at all.
    "png", "jpg", "tif", "gif", "bmp", "webp", "eps", "svg",
    # Video: never small, never a table.
    "mp4", "mov", "avi", "mkv", "wmv", "m4v",
}

#: The backstop. Deliberately generous: a results table legitimately runs to
#: hundreds of megabytes, and the thing that should stop a 226 MB video is its
#: media type, not its size.
MAX_FILE_BYTES = 200 * 1024 * 1024

#: Retained for the media types a reader may want to treat as tabular. No longer
#: used to vary a size limit.
TABULAR_MEDIA = {"csv", "tsv", "txt", "xlsx", "xls", "mtx"}

#: Names a bundle's own index goes by. Matched case-insensitively against the
#: stem, so `MANIFEST.txt`, `file_list.csv` and `README` all qualify.
MANIFEST_STEMS = ("manifest", "index", "readme", "contents", "file_list", "filelist")

#: A bundle index is small. Anything larger is a data file whose name happens to
#: be unfortunate, and reading it would cross out of this phase.
MANIFEST_MAX_BYTES = 256 * 1024


def media_type(name: str) -> str:
    """The media type implied by a filename's extension, or ``""``."""
    return MEDIA_TYPES.get(Path(name).suffix.lower(), "")


def looks_like_manifest(name: str, size_bytes: int | None = None) -> bool:
    """Whether a file's job is to describe the bundle rather than to be data.

    The single place this phase's boundary is decided. A file that passes may be
    read for the labels it gives other files; everything else is opaque. Both
    conditions matter: a results table called ``index.csv`` is data, and a
    40 MB ``README.pdf`` is a manuscript.
    """
    stem = Path(name).stem.lower()
    if not any(stem == s or stem.startswith(s) for s in MANIFEST_STEMS):
        return False
    if size_bytes is not None and size_bytes > MANIFEST_MAX_BYTES:
        return False
    return media_type(name) in ("txt", "csv", "tsv", "json", "xml", "html", "")


# ----------------------------------------------------------------------
# Record types
# ----------------------------------------------------------------------


@dataclass
class SupplementAttempt:
    """One rung and what it did."""

    route: str
    outcome: str
    note: str | None = None
    at: str | None = None

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"route": self.route, "outcome": self.outcome}
        if self.note:
            out["note"] = self.note
        if self.at:
            out["at"] = self.at
        return out

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> SupplementAttempt:
        return cls(
            route=payload["route"],
            outcome=payload["outcome"],
            note=payload.get("note"),
            at=payload.get("at"),
        )


@dataclass
class SupplementRetrieval:
    """How one file arrived, or why it did not."""

    route: str = "none"
    url: str | None = None
    retrieved_at: str | None = None
    attempted_at: str | None = None
    note: str | None = None

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"route": self.route}
        for key in ("url", "retrieved_at", "attempted_at", "note"):
            value = getattr(self, key)
            if value:
                out[key] = value
        return out

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> SupplementRetrieval:
        return cls(
            route=payload.get("route", "none"),
            url=payload.get("url"),
            retrieved_at=payload.get("retrieved_at"),
            attempted_at=payload.get("attempted_at"),
            note=payload.get("note"),
        )


@dataclass
class ArchiveMember:
    """One entry in an archive's member table."""

    member_path: str
    extracted: bool = False
    media_type: str = ""
    size_bytes: int | None = None
    path: str | None = None
    note: str | None = None

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "member_path": self.member_path,
            "extracted": self.extracted,
        }
        if self.media_type:
            out["media_type"] = self.media_type
        if self.size_bytes is not None:
            out["size_bytes"] = self.size_bytes
        if self.path:
            out["path"] = self.path
        if self.note:
            out["note"] = self.note
        return out

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> ArchiveMember:
        return cls(
            member_path=payload["member_path"],
            extracted=bool(payload.get("extracted")),
            media_type=payload.get("media_type", ""),
            size_bytes=payload.get("size_bytes"),
            path=payload.get("path"),
            note=payload.get("note"),
        )


@dataclass
class SupplementFile:
    """One supplementary file as the publisher packages it."""

    file_id: str
    status: str = "listed"
    filename: str | None = None
    media_type: str = ""
    label: str | None = None
    description: str | None = None
    description_source: str | None = None
    size_bytes: int | None = None
    bytes_transferred: int | None = None
    sha256: str | None = None
    path: str | None = None
    retrieval: SupplementRetrieval = field(default_factory=SupplementRetrieval)
    members: list[ArchiveMember] = field(default_factory=list)

    def describe(self, text: str, source: str) -> None:
        """Attach a harvested description, keeping the better-attested one.

        Verbatim or not at all: the text is stored as given. Where a second
        source offers a different description the first is kept and the second
        recorded as a note, because a blended description cannot be checked
        against anything. The article XML is harvested first, so it wins.
        """
        text = text.strip()
        if not text:
            return
        if self.description is None:
            self.description = text
            self.description_source = source
            return
        if text == self.description:
            return
        addition = f"{source} says: {text}"
        note = self.retrieval.note
        self.retrieval.note = f"{note}; {addition}" if note else addition

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"file_id": self.file_id, "status": self.status}
        for key in ("filename", "media_type", "label", "description",
                    "description_source", "sha256", "path"):
            value = getattr(self, key)
            if value:
                out[key] = value
        if self.size_bytes is not None:
            out["size_bytes"] = self.size_bytes
        if self.bytes_transferred is not None:
            out["bytes_transferred"] = self.bytes_transferred
        out["retrieval"] = self.retrieval.to_dict()
        if self.members:
            out["members"] = [m.to_dict() for m in self.members]
        return out

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> SupplementFile:
        return cls(
            file_id=payload["file_id"],
            status=payload.get("status", "listed"),
            filename=payload.get("filename"),
            media_type=payload.get("media_type", ""),
            label=payload.get("label"),
            description=payload.get("description"),
            description_source=payload.get("description_source"),
            size_bytes=payload.get("size_bytes"),
            bytes_transferred=payload.get("bytes_transferred"),
            sha256=payload.get("sha256"),
            path=payload.get("path"),
            retrieval=SupplementRetrieval.from_dict(payload.get("retrieval") or {}),
            members=[ArchiveMember.from_dict(m) for m in payload.get("members") or []],
        )


@dataclass
class Supplements:
    """Everything known about one paper's supplementary material."""

    files: list[SupplementFile] = field(default_factory=list)
    listing_sources: list[SupplementAttempt] = field(default_factory=list)
    attempts: list[SupplementAttempt] = field(default_factory=list)
    gaps: list[dict[str, Any]] = field(default_factory=list)
    caption_source: str | None = None
    listed_at: str | None = None
    fetched_at: str | None = None
    attempted_at: str | None = None

    def by_id(self, file_id: str) -> SupplementFile | None:
        for found in self.files:
            if found.file_id == file_id:
                return found
        return None

    def add(self, entry: SupplementFile) -> SupplementFile:
        """Take a listed file in, merging into an existing entry of that name."""
        existing = self.by_id(entry.file_id)
        if existing is None:
            self.files.append(entry)
            return entry
        if entry.description and not existing.description:
            existing.describe(entry.description, entry.description_source or "jats_caption")
        if entry.label and not existing.label:
            existing.label = entry.label
        if entry.size_bytes is not None and existing.size_bytes is None:
            existing.size_bytes = entry.size_bytes
        if entry.media_type and not existing.media_type:
            existing.media_type = entry.media_type
        return existing

    def drop_stale_gaps(self) -> list[dict[str, Any]]:
        """Remove gaps that name a file now `present`, and return what was dropped.

        Up to 0.3.1, a gap written for a deferred or missing supplement was
        never retracted once the file arrived by some other route: `_accept`
        retracts a file's own gap on arrival, but nothing revisited a gap
        belonging to a file that was already `present` when the record was
        written by an older build. `fetch --retry` does not reach these either,
        because an intact `present` file is never re-fetched. `migrate` is what
        clears them.
        """
        present_ids = {f.file_id for f in self.files if f.status == "present"}
        dropped = [g for g in self.gaps if g.get("file_id") in present_ids]
        if dropped:
            self.gaps = [g for g in self.gaps if g.get("file_id") not in present_ids]
        return dropped

    @property
    def counts(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for found in self.files:
            out[found.status] = out.get(found.status, 0) + 1
        return out

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"files": [f.to_dict() for f in self.files]}
        if self.listing_sources:
            out["listing_sources"] = [a.to_dict() for a in self.listing_sources]
        if self.attempts:
            out["attempts"] = [a.to_dict() for a in self.attempts]
        if self.gaps:
            out["gaps"] = self.gaps
        if self.caption_source:
            out["caption_source"] = self.caption_source
        for key in ("listed_at", "fetched_at", "attempted_at"):
            value = getattr(self, key)
            if value:
                out[key] = value
        return out

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> Supplements:
        return cls(
            files=[SupplementFile.from_dict(f) for f in payload.get("files") or []],
            listing_sources=[
                SupplementAttempt.from_dict(a) for a in payload.get("listing_sources") or []
            ],
            attempts=[SupplementAttempt.from_dict(a) for a in payload.get("attempts") or []],
            gaps=list(payload.get("gaps") or []),
            caption_source=payload.get("caption_source"),
            listed_at=payload.get("listed_at"),
            fetched_at=payload.get("fetched_at"),
            attempted_at=payload.get("attempted_at"),
        )


# ----------------------------------------------------------------------
# Consistency
# ----------------------------------------------------------------------


def cross_check_supplements(payload: dict[str, Any]) -> list[str]:
    """Rules about the supplements block the schema cannot express."""
    problems: list[str] = []
    files = payload.get("files") or []

    seen: set[str] = set()
    for entry in files:
        file_id = entry.get("file_id", "?")
        if file_id in seen:
            problems.append(f"{file_id}: listed twice")
        seen.add(file_id)

        status = entry.get("status")
        retrieval = entry.get("retrieval") or {}

        if status == "present":
            # `is None`, not truthiness. A zero-byte supplement is a real thing
            # a publisher serves — an author-manuscript bundle had one — and
            # `not 0` made it fail a check meant to catch absence, which left
            # the record unwritable and the paper unable to be re-attempted.
            if entry.get("path") is None:
                problems.append(f"{file_id}: status is 'present' but path is missing")
            if entry.get("size_bytes") is None:
                problems.append(f"{file_id}: status is 'present' but size_bytes is missing")
            if entry.get("bytes_transferred") is not None:
                problems.append(
                    f"{file_id}: present but still carries bytes_transferred from an "
                    "abandoned attempt"
                )
            if retrieval.get("route") in (None, "none", "jats_listing"):
                problems.append(
                    f"{file_id}: status is 'present' but no route is recorded as having "
                    "produced it"
                )
        else:
            if entry.get("path"):
                problems.append(f"{file_id}: status is {status!r} but a stored path is set")
            if entry.get("sha256"):
                problems.append(f"{file_id}: status is {status!r} but a digest is set")

        if status == "skipped" and not retrieval.get("note"):
            problems.append(
                f"{file_id}: status is 'skipped' but nothing says why it was passed over"
            )

        if status == "deferred" and not retrieval.get("note"):
            problems.append(
                f"{file_id}: status is 'deferred' but nothing says why, so a reader "
                "cannot tell it from a file nobody could get"
            )

        if entry.get("description") and not entry.get("description_source"):
            problems.append(
                f"{file_id}: has a description with no source, so it cannot be told "
                "apart from one somebody wrote"
            )
        if entry.get("description_source") and not entry.get("description"):
            problems.append(f"{file_id}: names a description source but carries no description")

        for member in entry.get("members") or []:
            if member.get("extracted") and not member.get("path"):
                problems.append(
                    f"{file_id}/{member.get('member_path')}: marked extracted with nowhere stored"
                )
            if not member.get("extracted") and member.get("path"):
                problems.append(
                    f"{file_id}/{member.get('member_path')}: not extracted but has a path"
                )

    # A skip is somebody's decision and needs no gap; a deferral is a question
    # nobody has answered and does.
    deferred = [f for f in files if f.get("status") == "deferred"]
    gap_ids = {g.get("file_id") for g in payload.get("gaps") or []}
    for entry in deferred:
        if entry.get("file_id") not in gap_ids:
            problems.append(
                f"{entry.get('file_id')}: deferred but no gap says what would fetch it"
            )

    present_ids = {f.get("file_id") for f in files if f.get("status") == "present"}
    for gap in payload.get("gaps") or []:
        if gap.get("file_id") in present_ids:
            problems.append(f"{gap['file_id']}: present but a gap still asks for it")

    return problems


def _inside(paper_dir: Path, relative: Any) -> Path | None:
    """The file a stored path names, if it resolves inside the paper directory.

    Resolved, so ``..``, an absolute path and a symlink that leads out are all
    the same refusal. ``None`` means it escapes.
    """
    if not isinstance(relative, str) or not relative:
        return None
    root = paper_dir.resolve()
    target = (root / relative).resolve()
    try:
        target.relative_to(root)
    except ValueError:
        return None
    return target


def _sha256_of(path: Path) -> str:
    """Streamed, because a supplement can be hundreds of megabytes."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def file_problems(
    entry: dict[str, Any], paper_dir: str | Path, *, verify_sha: bool = True
) -> list[str]:
    """Why a ``present`` entry's stored file does not match, or ``[]``.

    The per-file rules, shared by the check and by ``fetch --retry``, which
    resets an entry that fails them. ``verify_sha=False`` skips the digest, the
    one rule that reads the whole file, for a quick pass over a large store.
    """
    if entry.get("status") != "present" or entry.get("path") is None:
        return []
    target = _inside(Path(paper_dir), entry["path"])
    if target is None:
        return [f"path {entry['path']!r} is not inside the paper directory"]
    if not target.is_file():
        return [f"{entry['path']} is not on disk"]
    out: list[str] = []
    size = target.stat().st_size
    declared = entry.get("size_bytes")
    if declared is not None and size != declared:
        out.append(f"size_bytes is {declared} but {entry['path']} is {size} bytes")
    if verify_sha and entry.get("sha256") and _sha256_of(target) != entry["sha256"]:
        out.append(f"sha256 does not match {entry['path']}")
    return out


def check_on_disk(
    payload: dict[str, Any], paper_dir: str | Path, *, verify_sha: bool = True
) -> list[str]:
    """What the manifest says is stored, against what is stored.

    ``payload`` is a whole availability record, or a bare supplements block. A
    paper with no supplements has nothing to check. With ``verify_sha=False``
    the files are checked for existence and size only, so nothing is read.
    """
    block = payload.get("supplements", payload) if isinstance(payload, dict) else None
    if not block:
        return []
    root = Path(paper_dir)
    problems: list[str] = []
    for entry in block.get("files") or []:
        file_id = entry.get("file_id", "?")
        problems += [f"{file_id}: {reason}" for reason in file_problems(entry, root, verify_sha=verify_sha)]
        for member in entry.get("members") or []:
            if not member.get("extracted") or not member.get("path"):
                continue
            label = f"{file_id}/{member.get('member_path')}"
            found = _inside(root, member["path"])
            if found is None:
                problems.append(
                    f"{label}: path {member['path']!r} is not inside the paper directory"
                )
            elif not found.is_file():
                problems.append(f"{label}: extracted member {member['path']} is not on disk")
    return problems


# ----------------------------------------------------------------------
# Data-availability statements
# ----------------------------------------------------------------------

#: Repositories a data-availability statement commonly points at. Recognised so
#: the pointer can be reported, never so it can be scraped: an accession is
#: already actionable, and crawling arbitrary hosts is not this tool's job.
REPOSITORY_PATTERNS = (
    ("GEO", re.compile(r"\bGSE\d{3,}\b")),
    ("ArrayExpress", re.compile(r"\bE-[A-Z]{4}-\d+\b")),
    ("Zenodo", re.compile(r"\bzenodo\.org/record/\d+|10\.5281/zenodo\.\d+", re.I)),
    ("figshare", re.compile(r"\bfigshare\.com/[^\s)]+", re.I)),
    ("Dryad", re.compile(r"\b10\.5061/dryad\.[^\s)]+", re.I)),
    ("SRA", re.compile(r"\bPRJ[EDN][A-Z]\d+\b")),
    ("BioStudies", re.compile(r"\bS-[A-Z]{4}\d+\b")),
)

_AVAILABILITY_CUE = re.compile(
    r"(data|code|materials?)\s+(availability|accessibility)|available (at|from|in)"
    r"|deposited (in|at)|accession (number|code)",
    re.I,
)


def find_pointers(text: str) -> list[dict[str, str]]:
    """Repository pointers a paper's text names, with the sentence around them.

    A pointer is a gap with an address, not a file to go and get. The sentence
    is kept because an accession on its own rarely says which of a paper's
    datasets it is.
    """
    text = strip_markup(text)
    out: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        for name, pattern in REPOSITORY_PATTERNS:
            # Matched against the whole sentence, before any clipping. Clipping
            # first truncated an accession mid-string and produced a shorter one
            # that still looked real: `E-MTAB-10039` came back as `E-MTAB-100`,
            # indistinguishable from a genuine hit sitting beside forty of them.
            for match in pattern.finditer(sentence):
                key = (name, match.group(0))
                if key in seen:
                    continue
                seen.add(key)
                out.append({
                    "repository": name,
                    "accession": match.group(0),
                    "context": clip(sentence),
                })
    if not out:
        return out
    # A statement with no availability cue anywhere is a weaker signal; keep it,
    # but say so rather than presenting a bare accession as a finding.
    if not _AVAILABILITY_CUE.search(text):
        for entry in out:
            entry["note"] = "no data-availability wording nearby; accession found in passing"
    return out


_TAG = re.compile(r"<[^>]+>")
_ENTITY = re.compile(r"&(?:#\d+|#x[0-9a-fA-F]+|[a-zA-Z]+);")

#: How much of a sentence is kept as context. Applied on a word boundary.
CONTEXT_MAX_CHARS = 600


def strip_markup(text: str) -> str:
    """Tags and entities out, so a scanned sentence is prose.

    The text scanned for accessions is whatever is on disk, and for most papers
    that is the article XML. Left as-is, a quoted "sentence" came back as
    ``(2019)</xref> <ext-link xmlns:xlink="http://www.w3.org/1999/xlink" …`` —
    markup in a gap a person is being asked to act on.
    """
    if "<" not in text and "&" not in text:
        return text
    without = _TAG.sub(" ", text)
    without = _ENTITY.sub(" ", without)
    return without


def clip(sentence: str, limit: int = CONTEXT_MAX_CHARS) -> str:
    """A sentence shortened on a word boundary, with an ellipsis if shortened."""
    flat = " ".join(sentence.split())
    if len(flat) <= limit:
        return flat
    cut = flat[:limit].rsplit(" ", 1)[0]
    return f"{cut}…"


def pointer_gap(pointer: dict[str, str]) -> dict[str, Any]:
    """A repository pointer, said as a gap somebody can act on."""
    accession = pointer["accession"]
    repository = pointer["repository"]
    gap: dict[str, Any] = {
        "what": f"{repository} {accession}",
        "reason": (
            "the paper points at a repository rather than attaching the data; "
            "this tool deliberately does not fetch from arbitrary hosts"
        ),
        "action": f"retrieve {accession} from {repository} yourself if it is wanted",
    }
    if pointer.get("context"):
        gap["action"] += f' — the paper says: "{pointer["context"]}"'
    return gap


def now_stamp() -> str:
    return now()
