"""Pull the searchable parts out of a pasted reference.

Europe PMC's search requires every term in the query to match. A full reference
pasted whole carries volume, issue, pages, initials and "et al.", and that is
enough for it to match nothing at all. A person searching would type the title,
or the first author, year and journal. This module does that: it finds those
parts, and :func:`queries` turns them into fielded searches, strictest first.

Nothing here decides which paper a reference names. A parse that goes wrong
gives a worse search, not a wrong answer: the raw text is always the last
search tried, and whatever comes back is still candidates for a person to
choose from.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

#: A publication year, not part of a longer number.
_YEAR = re.compile(r"(?<![\d.])((?:19|20)\d{2})(?![\d])")

#: The locator after a year: ``2005;65:10946`` or ``2017;8(12):E368``.
_LOCATOR = re.compile(r"((?:19|20)\d{2})[a-z]?\s*;\s*(\d+)\s*(?:\([^)]*\))?\s*(?::\s*[\w-]+)?")

#: Nature style: ``Cell 184, 3573-3587 (2021)``.
_NATURE_LOCATOR = re.compile(r"\b(\d+)\s*,\s*[\w-]+(?:[\u2013-][\w-]+)?\s*\(((?:19|20)\d{2})\)")

#: APA style: ``Cell, 184(13), 3573-3587``.
_APA_LOCATOR = re.compile(r",\s*(\d+)\s*\(\d+\)\s*,\s*[\w-]+")

#: One author in a list: ``Cao Y``, ``Andersen-Nissen E``, ``Hao, Y.``, ``de la Prida LM``.
_AUTHOR = re.compile(
    r"^(?:[A-Z]\.\s*)*[\w'\u2019\-]+(?:\s+[\w'\u2019\-]+){0,3}"
    r"(?:\s+|,\s*)(?:[A-Z]{1,4}|(?:[A-Z]\.\s*-?){1,4})$"
)

_INITIALS = re.compile(r"^(?:[A-Z]{1,4}|(?:[A-Z]\.-?)+)$")

#: Where one part of a reference ends: a full stop, ? or ! followed by a space,
#: but not the full stop after an initial (``Hao Y. Integrated``) — that is
#: handled by recognising the author list as a whole.
_SENTENCE = re.compile(r"(?<=[.?!])\s+")

#: Words that are part of a reference's framing, not its title.
_ET_AL = re.compile(r"\bet\.?\s+al\.?", re.IGNORECASE)

#: Characters Europe PMC's tokenizer splits on anyway, and quotes that would
#: break the phrase.
_PUNCT = re.compile(r"[^\w\s]+", re.UNICODE)

#: DOIs, PMIDs and links. They are searched as identifiers when they are the
#: whole input; inside a reference they are noise to a title search.
_IDENTIFIERS = re.compile(
    r"(?:https?://\S+|\bdoi:\s*\S+|\b10\.\d{4,9}/\S+|\bPMID:?\s*\d+|\bPMC\d+)",
    re.IGNORECASE,
)

#: Fewer words than this and a "title" is more likely a journal or a fragment.
MIN_TITLE_WORDS = 4


@dataclass(frozen=True)
class Parsed:
    """What a reference says, as far as it could be told apart."""

    first_author: str | None = None
    year: int | None = None
    title: str | None = None
    journal: str | None = None
    volume: str | None = None


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _surname(chunk: str) -> str | None:
    """``Cao`` from ``Cao Y``, ``Hao`` from ``Hao, Y.``, ``de la Prida`` from ``de la Prida LM``."""
    chunk = _ET_AL.sub("", chunk).strip(" .,;&")
    if not chunk:
        return None
    first = chunk.split(",")[0].strip()
    words = first.split()
    while len(words) > 1 and _INITIALS.match(words[-1].rstrip(".")):
        words = words[:-1]
    while len(words) > 1 and re.fullmatch(r"(?:[A-Z]\.)+", words[0]):
        words = words[1:]  # "J. Smith" written initials-first
    name = " ".join(words).strip(" .")
    if not name or not re.search(r"[^\W\d_]{2,}", name):
        return None
    return name


def _looks_like_authors(segment: str) -> bool:
    """Whether a segment is an author list rather than a title.

    ``Chung GT, Lou WP, Chow C, To KF`` is long enough to win any contest on
    length, so it has to be recognised for what it is.
    """
    text = _ET_AL.sub("", segment).strip(" .,;&")
    if not text:
        return True
    text = re.sub(r"\s*&\s*|\s+and\s+", ", ", text)
    parts = [p.strip() for p in text.split(",") if p.strip()]
    # APA writes "Hao, Y., Hao, S." — a surname and its initials as two parts.
    joined: list[str] = []
    for part in parts:
        if joined and _INITIALS.match(part.replace(" ", "")):
            joined[-1] = f"{joined[-1]} {part}"
        else:
            joined.append(part)
    authorish = sum(1 for p in joined if _AUTHOR.match(p))
    return authorish >= max(1, len(joined) - 1) if len(joined) > 2 else authorish == len(joined)


def _split_parts(text: str) -> list[str]:
    """Split on sentence ends, keeping an author list's initials together.

    ``Cao Y, Zhu J. scRNASeqDB: A Database ... Genes (Basel). 2017;8(12):E368.``
    splits into the authors, the title, the journal and the locator. APA's
    ``Hao, Y., Hao, S., & Satija, R. (2021).`` splits on every initial, so a
    piece is joined back onto the one before when both together are still an
    author list that ends in a name. A title never ends in a name, so the full
    stop after the last author still separates the list from the title.
    """
    out: list[str] = []
    for piece in (p.strip() for p in _SENTENCE.split(text)):
        if not piece:
            continue
        if out and re.search(r"(?:^|[\s,])[A-Z]\.$", out[-1]):
            joined = f"{out[-1]} {piece}"
            if _looks_like_authors(joined) and _ends_in_author(joined):
                out[-1] = joined
                continue
        out.append(piece)
    return out


def _ends_in_author(text: str) -> bool:
    """Whether the last comma-separated part of ``text`` is a name with initials."""
    text = _ET_AL.sub("", text).strip(" .,;&")
    text = re.sub(r"\s*&\s*|\s+and\s+", ", ", text)
    parts = [p.strip() for p in text.split(",") if p.strip()]
    if not parts:
        return False
    last = parts[-1]
    if len(parts) > 1 and _INITIALS.match(last.replace(" ", "")):
        last = f"{parts[-2]} {last}"
    return bool(_AUTHOR.match(last)) or bool(_INITIALS.match(last.replace(" ", "")))


def _year(text: str) -> int | None:
    m = _LOCATOR.search(text)
    if m:
        return int(m.group(1))
    m = _NATURE_LOCATOR.search(text)
    if m:
        return int(m.group(2))
    m = re.search(r"\(((?:19|20)\d{2})[a-z]?\)", text)
    if m:
        return int(m.group(1))
    m = _YEAR.search(text)
    return int(m.group(1)) if m else None


def _volume(text: str) -> str | None:
    m = _LOCATOR.search(text)
    if m:
        return m.group(2)
    m = _NATURE_LOCATOR.search(text)
    if m:
        return m.group(1)
    m = _APA_LOCATOR.search(text)
    return m.group(1) if m else None


def _title(parts: list[str]) -> str | None:
    """The longest part that is neither the author list nor the locator."""
    best: str | None = None
    for part in parts[1:] if len(parts) > 1 else []:
        body = re.sub(r"^\(?(?:19|20)\d{2}[a-z]?\)?[.,]?\s*", "", part).strip()
        if _looks_like_authors(body) or _LOCATOR.search(body) or _NATURE_LOCATOR.search(body):
            # A title can share a part with a trailing locator only when the
            # full stop between them is missing; strip a locator off the end.
            for pattern in (_LOCATOR, _NATURE_LOCATOR):
                m = pattern.search(body)
                if m:
                    body = body[: m.start()]
            if _looks_like_authors(body):
                continue
        words = _PUNCT.sub(" ", body).split()
        if len(words) < MIN_TITLE_WORDS:
            continue
        if best is None or len(words) > len(_PUNCT.sub(" ", best).split()):
            best = body
    return _clean(best.rstrip(".")) if best else None


def _locator_journal(text: str, author_end: int, locator_start: int) -> str | None:
    """The journal in ``Collins et al., Cancer Res 2005;65:10946``."""
    between = text[author_end:locator_start]
    between = _ET_AL.sub("", between).strip(" .,;:")
    if not between or len(between.split()) > 8:
        return None
    return _clean(between)


def parse(text: str) -> Parsed | None:
    """The first author, year, title, journal and volume a reference gives.

    Returns ``None`` for text with no structure to find: a shorthand like
    ``Salay 2018 Nature midline thalamic circuit`` is already what a person
    would type into a search box, and is searched as it is.
    """
    text = _clean(_IDENTIFIERS.sub(" ", text))
    year = _year(text)
    volume = _volume(text)
    parts = _split_parts(text)

    if len(parts) >= 2:
        author = _surname(parts[0]) if _looks_like_authors(parts[0]) else None
        title = _title(parts)
        if title or (author and volume):
            return Parsed(first_author=author, year=year, title=title, volume=volume)

    # No sentences: the author-journal-locator form, which has no title.
    m = _LOCATOR.search(text)
    if m and m.start() > 0:
        head = text[: m.start()]
        cut = re.search(r"\bet\.?\s+al\.?|,", head)
        author_end = cut.end() if cut else 0
        author = _surname(head[: cut.start()] if cut else head.split()[0])
        journal = _locator_journal(text, author_end, m.start())
        if author and journal:
            return Parsed(
                first_author=author, year=int(m.group(1)), journal=journal, volume=m.group(2)
            )
    return None


def _phrase(value: str) -> str:
    return '"' + _clean(_PUNCT.sub(" ", value)) + '"'


def queries(text: str) -> list[str]:
    """Searches to try in order, strictest first. The raw text is always last.

    A title is the most specific thing a reference carries, so it goes first,
    narrowed by year where there is one: a title search with the year wrong
    finds nothing, and the next search drops the year. Without a title, the
    first author, year, volume and journal together usually name one paper.
    """
    raw = _clean(text)
    parsed = parse(raw)
    out: list[str] = []
    if parsed is not None:
        if parsed.title:
            title = f"TITLE:{_phrase(parsed.title)}"
            if parsed.year:
                out.append(f"{title} AND PUB_YEAR:{parsed.year}")
            out.append(title)
        if parsed.first_author and parsed.year and (parsed.volume or parsed.journal):
            terms = [f"AUTH:{_phrase(parsed.first_author)}", f"PUB_YEAR:{parsed.year}"]
            if parsed.volume:
                terms.append(f"VOLUME:{parsed.volume}")
            if parsed.journal:
                terms.append(f"JOURNAL:{_phrase(parsed.journal)}")
            out.append(" AND ".join(terms))
    out.append(raw)
    seen: set[str] = set()
    return [q for q in out if not (q in seen or seen.add(q))]
