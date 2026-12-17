"""How much of what goes wrong with a cited identifier does ``check-refs`` catch?

The thing under test is ``paper-access check-refs``, the logic behind the
``check_refs`` hook: ``refs.check_document``, which reads every DOI, PMID and
PMCID a written document cites and reports the ones the paper store does not
hold. It exists to catch an identifier that was recalled rather than read.

The clean document cites four papers in the forms people actually write (a bare
DOI, ``doi:``, a doi.org URL, ``PMID: n``, ``PMC…``), and every identifier in it
is in the store. It passes before anything is mutated. Each class below is one
specific way a citation goes wrong, applied one at a time to every identifier it
fits. So the rates measure the check against these mutations. They do not
measure how often an agent really gets an identifier wrong in each way.

Three groups:

* **catchable**: an identifier that is not in the store, or a search
  candidate's identifier stated as fact. The check must flag *that identifier*,
  not merely complain about something. Expected rate 100%.
* **control**: a change that leaves every citation correct (case, a URL form, a
  trailing full stop, a reworded sentence, a candidate asked about in other
  words). Flagging one is a false alarm, and a check that cries wolf gets
  switched off. Expected rate 0%.
* **not catchable**: wrong, and invisible to a check that only asks "is this
  identifier in the store?". Expected rate 0%. These are limits to state, not
  failures to fix:

  - ``doi_of_other_stored_paper``: a real, stored DOI cited for the wrong paper.
  - ``bare_pmid_digit_changed``: a PMID written as a bare number. The extractor
    counts a PMID only when it says ``PMID``, because a bare number in prose is
    a number.

``unconfirmed_candidate_cited`` was a stated limit until #78: the store holds a
candidate's PMID, so stating it as fact passed. It is now catchable. A candidate
passes only in a sentence that asks about it ("may be", "confirm", a question
mark). That is a heuristic: a claim worded like a question still gets through.

    python3 evals/paper-access/refs_catch_rate.py            # the table, as markdown
    python3 evals/paper-access/refs_catch_rate.py --json     # ... as JSON

Deterministic, offline, free. Needs ``paper-access`` installed.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path

from paper_access import refs, store
from paper_access.ids import DOI_RE, Identifier, normalise_doi, normalise_pmcid, normalise_pmid
from paper_access.record import Attempt, Availability, LocalSource, Metadata

NOW = "2026-01-01T00:00:00+00:00"

#: (title, doi, pmid, pmcid). Synthetic: they only have to be in the store.
PAPERS = [
    ("A transcriptomic atlas of the mouse cortex", "10.1038/s41586-023-06812-z",
     "37993710", "PMC10689234"),
    ("Spatial organisation of the developing human gut", "10.1016/j.cell.2024.02.015",
     "38428420", "PMC10947121"),
    ("Single-cell profiling of the adult zebrafish retina", "10.1126/science.adf4425",
     "37410814", "PMC10532244"),
]
#: A paper in the store with a PMID that came from a search and was never confirmed.
CANDIDATE = ("A review of cell-type nomenclature", "10.1186/s13059-021-02373-9", "33952317")

#: Real-looking identifiers that are not in the store.
UNSTORED_DOI = "10.1101/2023.05.01.538999"
UNSTORED_PMID = "29999999"

#: One match: (text, kind, value). ``value`` is the normalised identifier the
#: check should name, for a mutation that makes one.
Result = tuple[str, str, str] | None
Mutation = Callable[[str, int], Result]


def document() -> str:
    a, b, c = PAPERS
    return (
        "# Notes on the corpus\n\n"
        f"1. {a[0]} (doi:{a[1]}; PMID: {a[2]}; {a[3]}) reports the cortical classes.\n"
        f"2. {b[0]} is at https://doi.org/{b[1]}, PMID {b[2]}, and also {b[3]}.\n"
        f"3. {c[0]}: {c[1]}, PMID: {c[2]}, {c[3]}.\n"
        f"4. Reference list entry for the gut paper: {b[2]}.\n"
        f"5. {CANDIDATE[0]} may be PMID: {CANDIDATE[2]}; please confirm.\n"
    )


def build_store(root: Path) -> None:
    for title, doi, pmid, pmcid in PAPERS:
        store.write(root, Availability(
            input=doi,
            ids={
                "doi": Identifier.given(doi),
                "pmid": Identifier(pmid, "europepmc", NOW),
                "pmcid": Identifier(pmcid, "europepmc", NOW),
            },
            route="europepmc",
            local_source=LocalSource(kind="jats", path="source/paper.jats.xml",
                                     sha256="a" * 64, bytes=42),
            metadata=Metadata(source_api="europepmc", retrieved_at=NOW, title=title),
            attempts=[Attempt("europepmc", "ok")],
            fetched_at=NOW,
        ))
    title, doi, pmid = CANDIDATE
    store.write(root, Availability(
        input=doi,
        ids={"doi": Identifier.given(doi), "pmid": Identifier(pmid, "europepmc", NOW, False)},
        route="none",
        attempts=[Attempt("europepmc", "unavailable")],
        gap={"what": title, "reason": "no route produced the text", "action": "adopt a copy"},
    ))


def problems(text: str, root: Path) -> list[dict]:
    """What ``check-refs`` reports for a document."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "report.md"
        path.write_text(text, encoding="utf-8")
        return refs.check_document(path, root)


# -- helpers: find the i-th occurrence of an identifier and rewrite it -----


def _nth(pattern: re.Pattern[str], text: str, i: int, group: int = 0) -> re.Match[str] | None:
    matches = list(pattern.finditer(text))
    return matches[i] if i < len(matches) else None


def _splice(text: str, match: re.Match[str], group: int, new: str) -> str:
    return text[: match.start(group)] + new + text[match.end(group):]


def _doi_value(match: re.Match[str]) -> str:
    return normalise_doi(match.group(0))


def _digit_changed(value: str) -> str:
    """The last digit, +1 mod 10."""
    for at in range(len(value) - 1, -1, -1):
        if value[at].isdigit():
            return value[:at] + str((int(value[at]) + 1) % 10) + value[at + 1:]
    return value + "1"


def _doi_mutation(change: Callable[[str], str], *, urls_only: bool = False) -> Mutation:
    def mutate(text: str, i: int) -> Result:
        pattern = re.compile(r"(?<=https://doi\.org/)" + DOI_RE.pattern) if urls_only else DOI_RE
        match = _nth(pattern, text, i)
        if match is None:
            return None
        old = _doi_value(match)
        new = change(old)
        # Keep what followed the DOI in the text (a ';' or ')'): only the value moves.
        raw = match.group(0)
        trailing = raw[len(raw.rstrip(".,;:)]}>\"'")):]
        return _splice(text, match, 0, new + trailing), "doi", normalise_doi(new)
    return mutate


PMID_RE = re.compile(r"\bPMID[:\s]\s*(\d{1,8})\b", re.IGNORECASE)
PMCID_RE = re.compile(r"\bPMC(\d+)\b", re.IGNORECASE)
BARE_PMID_RE = re.compile(r"(?<=: )(\d{7,8})(?=\.\n)")


def doi_digit_changed(text, i):
    """The last digit of a DOI is one out."""
    return _doi_mutation(_digit_changed)(text, i)


def doi_prefix_digit_changed(text, i):
    """A digit of the registrant prefix is one out (10.1038 becomes 10.1039)."""
    def change(value):
        head, _, tail = value.partition("/")
        return _digit_changed(head) + "/" + tail
    return _doi_mutation(change)(text, i)


def doi_truncated(text, i):
    """A DOI cut short, as a recalled one often is."""
    return _doi_mutation(lambda v: v[:-3])(text, i)


def doi_extended(text, i):
    """A DOI with characters added to its suffix."""
    return _doi_mutation(lambda v: v + "1")(text, i)


def doi_of_an_unstored_paper(text, i):
    """A well-formed DOI of a paper that is not in the store."""
    return _doi_mutation(lambda v: UNSTORED_DOI)(text, i)


def doi_in_a_url_mutated(text, i):
    """A one-digit error inside a https://doi.org/ link."""
    return _doi_mutation(_digit_changed, urls_only=True)(text, i)


def pmid_digit_changed(text, i):
    """A PMID with the last digit one out."""
    match = _nth(PMID_RE, text, i)
    if match is None:
        return None
    new = _digit_changed(match.group(1))
    return _splice(text, match, 1, new), "pmid", normalise_pmid(new)


def pmid_digit_dropped(text, i):
    """A PMID with a digit missing."""
    match = _nth(PMID_RE, text, i)
    if match is None:
        return None
    new = match.group(1)[:-1]
    return _splice(text, match, 1, new), "pmid", normalise_pmid(new)


def pmcid_digit_changed(text, i):
    """A PMCID with the last digit one out."""
    match = _nth(PMCID_RE, text, i)
    if match is None:
        return None
    new = _digit_changed(match.group(1))
    return _splice(text, match, 1, new), "pmcid", normalise_pmcid("PMC" + new)


def pmid_written_as_pmcid(text, i):
    """A PMID given a PMC prefix, the two numbers being confused."""
    match = _nth(PMID_RE, text, i)
    if match is None:
        return None
    new = "PMC" + match.group(1)
    return text[: match.start()] + new + text[match.end():], "pmcid", normalise_pmcid(new)


# -- controls: every citation is still correct ----------------------------


def doi_uppercased(text, i):
    """A stored DOI in capitals. DOIs are case-insensitive."""
    match = _nth(DOI_RE, text, i)
    if match is None:
        return None
    return _splice(text, match, 0, match.group(0).upper()), "", ""


def doi_prefixed_as_a_url(text, i):
    """``doi:`` rewritten as a doi.org link."""
    match = _nth(re.compile(r"doi:(?=10\.)"), text, i)
    if match is None:
        return None
    return _splice(text, match, 0, "https://doi.org/"), "", ""


def doi_with_a_trailing_full_stop(text, i):
    """A DOI that ends a sentence."""
    match = _nth(DOI_RE, text, i)
    if match is None:
        return None
    return text[: match.end()] + "." + text[match.end():], "", ""


def pmid_without_a_colon(text, i):
    """``PMID: n`` written ``PMID n``."""
    match = _nth(re.compile(r"PMID: (?=\d)"), text, i)
    if match is None:
        return None
    return _splice(text, match, 0, "PMID "), "", ""


def reworded_prose(text, i):
    """The sentences around the identifiers are changed; the identifiers are not."""
    if i:
        return None
    return text.replace("reports", "describes").replace("Notes on", "Summary of"), "", ""


# -- not catchable ---------------------------------------------------------


def doi_of_another_stored_paper(text, i):
    """A real stored DOI cited where another paper was meant."""
    match = _nth(re.compile(re.escape(PAPERS[0][1])), text, i)
    if match is None:
        return None
    return _splice(text, match, 0, PAPERS[2][1]), "doi", normalise_doi(PAPERS[2][1])


def bare_pmid_digit_changed(text, i):
    """A PMID written as a bare number, one digit out."""
    match = _nth(BARE_PMID_RE, text, i)
    if match is None:
        return None
    new = _digit_changed(match.group(1))
    return _splice(text, match, 1, new), "pmid", new


def candidate_asked_in_other_words(text, i):
    """A candidate's PMID, still put to the user as a question, worded differently."""
    if i:
        return None
    asked = f"may be PMID: {CANDIDATE[2]}; please confirm."
    if asked not in text:
        return None
    return text.replace(asked, f"is possibly PMID: {CANDIDATE[2]} (unconfirmed)."), "pmid", ""


def unconfirmed_candidate_cited(text, i):
    """A candidate's PMID, still unconfirmed, restated as settled fact."""
    if i:
        return None
    asked = f"may be PMID: {CANDIDATE[2]}; please confirm."
    stated = f"is PMID: {CANDIDATE[2]}."
    if asked not in text:
        return None
    return text.replace(asked, stated), "pmid", CANDIDATE[2]


GROUPS: dict[str, dict[str, Mutation]] = {
    "catchable": {
        "doi_digit_changed": doi_digit_changed,
        "doi_prefix_digit_changed": doi_prefix_digit_changed,
        "doi_truncated": doi_truncated,
        "doi_extended": doi_extended,
        "doi_of_an_unstored_paper": doi_of_an_unstored_paper,
        "doi_in_a_url_mutated": doi_in_a_url_mutated,
        "pmid_digit_changed": pmid_digit_changed,
        "pmid_digit_dropped": pmid_digit_dropped,
        "pmcid_digit_changed": pmcid_digit_changed,
        "pmid_written_as_pmcid": pmid_written_as_pmcid,
        "unconfirmed_candidate_cited": unconfirmed_candidate_cited,
    },
    "control": {
        "doi_uppercased": doi_uppercased,
        "doi_prefixed_as_a_url": doi_prefixed_as_a_url,
        "doi_with_a_trailing_full_stop": doi_with_a_trailing_full_stop,
        "pmid_without_a_colon": pmid_without_a_colon,
        "reworded_prose": reworded_prose,
        "candidate_asked_in_other_words": candidate_asked_in_other_words,
    },
    "not_catchable": {
        "doi_of_another_stored_paper": doi_of_another_stored_paper,
        "bare_pmid_digit_changed": bare_pmid_digit_changed,
    },
}
MUTATIONS: dict[str, Mutation] = {n: m for g in GROUPS.values() for n, m in g.items()}
CATCHABLE = set(GROUPS["catchable"])
CONTROLS = set(GROUPS["control"])
NOT_CATCHABLE = set(GROUPS["not_catchable"])


def measure() -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        build_store(root)
        clean = document()
        result: dict = {"unmutated": {"problems": problems(clean, root)}, "mutations": {}}

        for group, members in GROUPS.items():
            for name, mutate in members.items():
                applied = caught = 0
                i = 0
                while (found := mutate(clean, i)) is not None:
                    text, kind, value = found
                    flagged = problems(text, root)
                    applied += 1
                    if group == "catchable":
                        # It must name the identifier that was altered.
                        caught += any(
                            (p["kind"], p["value"]) == (kind, value) for p in flagged
                        )
                    else:
                        caught += bool(flagged)
                    i += 1
                result["mutations"][name] = {
                    "group": group,
                    "applied": applied,
                    "caught": caught,
                    "rate": round(caught / applied, 3) if applied else None,
                    "what": (mutate.__doc__ or name).strip().splitlines()[0],
                }
    return result


def markdown(result: dict) -> str:
    found = result["unmutated"]["problems"]
    lines = [
        f"Unmutated: {'clean' if not found else str(len(found)) + ' problem(s)'}.",
        "",
        "| class | group | applied | flagged | rate | expected |",
        "|---|---|---|---|---|---|",
    ]
    expected = {"catchable": "100%", "control": "0%", "not_catchable": "0% (a limit)"}
    for name, m in result["mutations"].items():
        rate = "—" if m["rate"] is None else f"{m['rate']:.0%}"
        lines.append(f"| `{name}` | {m['group']} | {m['applied']} | {m['caught']} | {rate} | "
                     f"{expected[m['group']]} |")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    result = measure()
    sys.stdout.write(json.dumps(result, indent=2) + "\n" if args.json else markdown(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
