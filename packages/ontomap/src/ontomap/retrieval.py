"""Finding candidate terms for a string, and deciding when a candidate is an answer.

Three channels, deliberately separate, because they have complementary recall
and because a candidate is worth more when more than one of them found it.

**A. Exact lookup** -- every term whose label or any synonym equals the string.
One batched query. Highest precision, and surprisingly the best recall on short
strings: `skin` -> `skin of body`, `Muscle` -> `muscle organ`, `Adrenal` ->
`adrenal gland` are all invisible to ranked search at any depth and all one
lookup away, through *related* and *broad* synonyms.

**B. Ranked search** -- OLS4, queried on the raw string and on its normalised
form. Better on long or unusual phrasings; `embryo head` and `fetal liver
tissue` are only reachable here. Kept shallow: measured over 18 strings,
widening from 5 to 20 results gained nothing, and 50 gained one case at rank 46.
Depth also makes refusal harder, because a longer list of plausible wrong terms
is what a reviewer has to say no to.

**C. Generalisation** -- when search returns a cluster of terms *more specific*
than the query, the query may name what contains them. Taking the common
``part_of`` ancestors of the hits finds `skin of body` at rank 1 covering 20/20,
which neither other channel ranks usefully.

Only two things may be **assigned**: a unique exact label, and a unique exact
synonym that is not a grouping class. Everything else is a candidate with its
provenance attached. That is not a policy that has to be enforced rule by rule
-- there is no similarity score anywhere in this module's assignment path, so
assigning on one is not expressible.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .lexical import is_grouping_class, is_uninformative, normalise
from .match import Match
from .ols import Ols
from .ubergraph import ALL_SCOPES, CONTAINMENT, Ubergraph

# Below this share of the search hits, a shared ancestor is not a generalisation
# of the result set, just something one hit happens to sit inside. Ranking by
# information content with no floor at all surfaced `inguinal part of abdomen`
# for `skin` (1 of 20 hits, ic 77.4).
GENERALISATION_FLOOR = 0.5

SEARCH_ROWS = 20


@dataclass
class Candidate:
    id: str
    label: str | None = None
    definition: str | None = None
    channels: dict[str, dict[str, Any]] = field(default_factory=dict)
    assignable: bool = False

    @property
    def support(self) -> int:
        """How many independent channels proposed this term.

        The most informative signal available, and the one that separates the
        cases where generalisation is right from the case where it is not.
        `skin` and `Cerebrum` are each found by exact lookup *and* by
        generalisation; `mid vertebrae` -- which has no defensible answer -- is
        found only by generalisation. Neither a coverage threshold nor a lexical
        check separates those, and this does.
        """
        return len(self.channels)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "label": self.label,
            "definition": self.definition,
            "channels": self.channels,
            "support": self.support,
            "assignable": self.assignable,
        }


def gather(
    strings: list[str],
    *,
    ubergraph: Ubergraph,
    ols: Ols | None,
    prefix: str = "UBERON",
    ontology: str = "uberon",
    generalise: bool = True,
) -> dict[str, list[Candidate]]:
    """Run every channel over every string and merge by term, keeping provenance."""
    wanted = [s.strip() for s in strings if s and s.strip()]
    if not wanted:
        return {}

    # Channel A, plus the normalised form of each string as a second key. The
    # normalisation is query expansion, never a matching rule: `fetal liver
    # tissue` only reaches `liver` because the query is stripped, and stripping
    # the *ontology* side instead is what once collapsed `adrenal tissue` onto
    # `adrenal`.
    queries: dict[str, set[str]] = {}
    for text in wanted:
        forms = {text.lower()}
        reduced = normalise(text)
        if reduced:
            forms.add(reduced)
        queries[text] = forms
    lookup = ubergraph.terms_for_strings(
        sorted({f for forms in queries.values() for f in forms}),
        prefix=prefix,
        scopes=ALL_SCOPES,
    )

    merged: dict[str, dict[str, Candidate]] = {text: {} for text in wanted}

    def add(text: str, term_id: str, label: str | None, channel: str, evidence: dict) -> Candidate:
        found = merged[text].get(term_id)
        if found is None:
            found = Candidate(id=term_id, label=label)
            merged[text][term_id] = found
        if found.label is None:
            found.label = label
        found.channels.setdefault(channel, evidence)
        return found

    for text in wanted:
        for form in queries[text]:
            for hit in lookup.get(form, []):
                add(text, hit["id"], hit["label"], "exact_lookup",
                    {"via": hit["via"], "matched_on": hit["matched_on"],
                     "query": form, "exact_query": form == text.lower()})

    # Channel B, then channel C as a *single* grouped query over every string.
    # Q4 binds a group label per term, so generalising 6 strings over 114 hits
    # is one request. Doing it per string instead throws that away and the run
    # stops being affordable.
    groups: dict[str, list[str]] = {}
    if ols is not None:
        for text in wanted:
            hits: list[dict[str, Any]] = []
            for form in sorted(queries[text]):
                for rank, hit in enumerate(
                    ols.search(form, ontology=ontology, rows=SEARCH_ROWS), start=1
                ):
                    add(text, hit["id"], hit["label"], "search",
                        {"rank": rank, "query": form})
                    hits.append(hit)
            if generalise and len(hits) >= 3:
                groups[text] = sorted({h["id"] for h in hits})

    if groups:
        shared = ubergraph.shared_ancestors(
            groups, via=CONTAINMENT, prefix=prefix, min_coverage=GENERALISATION_FLOOR
        )
        for text, ancestors in shared.items():
            for ancestor in ancestors:
                if ancestor["coverage"] < GENERALISATION_FLOOR:
                    continue
                if is_grouping_class(ancestor["label"]) or is_uninformative(ancestor["label"]):
                    continue
                add(text, ancestor["id"], ancestor["label"], "generalisation",
                    {"covers": ancestor["covers"], "of": ancestor["of"],
                     "coverage": round(ancestor["coverage"], 3),
                     "information_content": ancestor["information_content"],
                     "generalised_over": groups[text][:10]})

    out: dict[str, list[Candidate]] = {}
    for text, found in merged.items():
        for candidate in found.values():
            candidate.assignable = _is_assignable(candidate)
        out[text] = sorted(
            found.values(), key=lambda c: (c.support, c.assignable), reverse=True
        )
    return out


def _is_assignable(candidate: Candidate) -> bool:
    """Only an exact label, or an exact synonym that is not a grouping class.

    `skin` is a *unique exact synonym* of `zone of skin`, a grouping class,
    while `skin of body` carries it only as a related synonym. Uniqueness alone
    would assign the wrong term with no hesitation at all.

    The query may be the author's string or its normalised form -- "fetal liver
    tissue" reaching `liver` is an identity match on everything the author said
    that carries anatomical content. Which form matched is recorded and names a
    different rule, so per-path evaluation scores the two separately. That
    matters: the normalised path was wrong on all 15 of its firings in the one
    real evaluation run, though for a reason that can no longer occur -- the
    *ontology* side was being normalised too, collapsing `adrenal tissue` onto
    `adrenal`.
    """
    evidence = candidate.channels.get("exact_lookup")
    if not evidence:
        return False
    if evidence["via"] == "label":
        return True
    return evidence["via"] == "exact" and not is_grouping_class(candidate.label)


def resolve(raw: str, candidates: list[Candidate]) -> Match:
    """Turn a candidate set into an answer, or into a refusal with the set attached."""
    text = (raw or "").strip()
    assignable = [c for c in candidates if c.assignable]

    def tier(exact_query: bool, via: str) -> list[Candidate]:
        return [
            c for c in assignable
            if c.channels["exact_lookup"].get("exact_query") is exact_query
            and c.channels["exact_lookup"]["via"] == via
        ]

    # Four tiers, strongest first. A label beats a synonym and the author's own
    # string beats its normalised form; within a tier, two matches is an
    # ambiguity the string cannot settle, not a tie to break.
    tiers = (
        (tier(True, "label"), "exact_label", "exact label"),
        (tier(True, "exact"), "exact_synonym", "exact synonym"),
        (tier(False, "label"), "normalised_label", "exact label of the normalised form"),
        (tier(False, "exact"), "normalised_synonym", "exact synonym of the normalised form"),
    )
    for group, rule, described in tiers:
        if len(group) == 1:
            winner = group[0]
            via = winner.channels["exact_lookup"]
            return Match(
                raw=raw, term_id=winner.id, term_name=winner.label,
                rule=rule, match_type="exact",
                candidates=[c.to_dict() for c in candidates if c.id != winner.id],
                needs_review=not via.get("exact_query"),
                rationale=(
                    f"{text!r} is the {described} of {winner.id} ({winner.label!r})."
                    + ("" if via.get("exact_query")
                       else f" The author's string normalises to {via['query']!r}; "
                            "only words carrying no anatomical content were dropped, "
                            "and the ontology side was not normalised.")
                ),
            )
        if len(group) > 1:
            return Match(
                raw=raw, rule="ambiguous_exact_match", needs_review=True,
                candidates=[c.to_dict() for c in group],
                rationale=(
                    f"{len(group)} terms carry {text!r} as an {described}: "
                    + ", ".join(f"{c.id} ({c.label!r})" for c in group)
                    + ". The string cannot choose between them."
                ),
            )

    corroborated = [c for c in candidates if c.support > 1]
    return Match(
        raw=raw, rule="candidates_only", needs_review=True,
        candidates=[c.to_dict() for c in candidates],
        rationale=(
            f"No exact label or exact synonym matched {text!r}. "
            f"{len(candidates)} candidate(s) attached for judgement, "
            f"{len(corroborated)} of them proposed by more than one channel; "
            "none assigned."
        ),
    )


class Retriever:
    """Bound to one ontology; gathers candidates and turns them into answers.

    Carried around instead of a prebuilt table because composite strings need
    candidates for their parts, which are not known until the string is split.
    Results are memoised per string, so a part that also appears as a whole
    string costs one lookup.
    """

    def __init__(
        self,
        ubergraph: Ubergraph,
        ols: Ols | None = None,
        *,
        prefix: str = "UBERON",
        ontology: str = "uberon",
        generalise: bool = True,
    ):
        self.ubergraph = ubergraph
        self.ols = ols
        self.prefix = prefix
        self.ontology = ontology
        self.generalise = generalise
        self._seen: dict[str, list[Candidate]] = {}

    def candidates(self, strings: list[str]) -> dict[str, list[Candidate]]:
        fresh = [s for s in strings if s and s.strip() and s not in self._seen]
        if fresh:
            self._seen.update(
                gather(
                    fresh,
                    ubergraph=self.ubergraph,
                    ols=self.ols,
                    prefix=self.prefix,
                    ontology=self.ontology,
                    generalise=self.generalise,
                )
            )
        return {s: self._seen.get(s, []) for s in strings}

    def prefetch(self, strings: list[str]) -> None:
        """Gather candidates for every string in one pass.

        Callers that know their whole worklist should use this. Resolving one
        string at a time still works and still memoises, but it runs Q1 and Q4
        once per string instead of once for the run, which is the difference
        between a few seconds and minutes.
        """
        self.candidates(list(dict.fromkeys(strings)))

    def resolve(self, raw: str) -> Match:
        return resolve(raw, self.candidates([raw]).get(raw, []))
