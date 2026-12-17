"""Turn a structured reference into the rough citation a person would type.

The gold is the structured reference; the string is derived from it
deterministically, so a case can always be re-rendered and a test can check it.
Three styles, because real citations come in all of them: a shorthand with no
volume or pages (``Salay 2018 Nature midline thalamic circuit``), an
author-journal-locator form with no title, and a full reference.
"""

from __future__ import annotations

import re
import zlib

STYLES = ("short", "journal", "full")

_INITIALS = re.compile(r"^[A-Z]{1,4}$")


def surname(author_string: str) -> str:
    """The first author's surname from ``"Salay LD, Ishiko N, Huberman AD."``."""
    first = author_string.strip().rstrip(".").split(",")[0].strip()
    words = first.split()
    if len(words) > 1 and _INITIALS.match(words[-1]):
        words = words[:-1]
    return " ".join(words)


def clean_title(title: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"</?[a-zA-Z][^>]*>", "", title)).strip().rstrip(".")


def style_for(key: str) -> str:
    """A style chosen by the case's own key, so it never depends on run order."""
    return STYLES[zlib.crc32(key.encode()) % len(STYLES)]


def rendered_style(ref: dict, style: str) -> str:
    """The style :func:`render` really produces: a style that needs a field the
    entry lacks falls back to ``short``. Every chimera is short, whatever its
    case says, because its volume and pages are dropped."""
    if style == "journal" and ref.get("volume") and ref.get("pages"):
        return "journal"
    if style == "full" and ref.get("volume"):
        return "full"
    return "short"


def render(ref: dict, style: str) -> str:
    """The citation string for one reference entry, in one style.

    ``ref`` has ``authors`` (the author string), ``title``, ``journal``,
    ``year`` and, where known, ``volume``, ``issue`` and ``pages``. A style that
    needs a field the entry lacks falls back to ``short``.
    """
    last = surname(ref["authors"])
    title = clean_title(ref["title"])
    journal = ref.get("journal") or ""
    year = ref.get("year")
    style = rendered_style(ref, style)
    if style == "journal":
        return f"{last} et al., {journal} {year};{ref['volume']}:{ref['pages']}"
    if style == "full":
        issue = f"({ref['issue']})" if ref.get("issue") else ""
        pages = f":{ref['pages']}" if ref.get("pages") else ""
        return f"{ref['authors'].strip()} {title}. {journal}. {year};{ref['volume']}{issue}{pages}."
    words = " ".join(title.split()[:6])
    return f"{last} {year} {journal} {words}".replace("  ", " ").strip()
