"""Check a map-to-ontology report: its shape, then every term it names.

A mapping is a CURIE and a label side by side. A CURIE typed from memory, one
digit off (``UBERON:0016540`` occipital cortex against ``UBERON:0016530``
parietal cortex), a term imported into the ontology rather than defined by it,
or a label copied from the input rather than the ontology all read perfectly
well, and anything built on the report inherits them. This checks what can be
checked without judgement:

- the report's shape, against ``schemas/report.schema.json`` (the same file the
  skill ships beside SKILL.md; a test keeps the two identical);
- every CURIE, the answer and each rejected rival, is a term of the ontology the
  report names, in OLS4;
- the answer is not obsolete;
- the answer is in the ontology's own namespace: defined by it, under its
  preferred prefix, not a CL or GO term Uberon imports;
- each label given is that term's label (case and spacing aside), not a synonym,
  not the input's wording, and not another term's label.

It cannot tell a real term with its own label that is the wrong sense for the
record (``cerebral cortex`` for a kidney sample); that is the skill's judgement,
and the evals measure it.

A lookup that could not run is reported as unchecked, never as a pass.
"""

from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor
from importlib import resources
from pathlib import Path
from typing import Any, Protocol

from jsonschema import Draft202012Validator

from .transport import HTTPStatusError, Transport, TransportError

SUFFIX = ".mapping.json"


class Unavailable(Exception):
    """OLS4 could not be asked; the term is unchecked, not wrong."""


class NoSuchOntology(Exception):
    """OLS4 answered, and holds no ontology by that id."""


class Lookup(Protocol):
    def prefix(self, ontology: str) -> str | None:
        """The ontology's preferred CURIE prefix, or None if it declares none.
        Raises NoSuchOntology or Unavailable."""

    def term(self, ontology: str, curie: str) -> dict | None:
        """``{label, synonyms, obsolete, replaced_by, defining}`` or None when
        the ontology has no such term. Raises NoSuchOntology or Unavailable."""


def _is_404(exc: BaseException) -> bool:
    cause = exc.__cause__
    return isinstance(cause, HTTPStatusError) and cause.status == 404


class OLS4Lookup:
    """The real lookup. One request per ontology and per CURIE, cached."""

    def __init__(self, transport: Transport | None = None):
        self.t = transport or Transport()
        self._prefix: dict[str, str | None] = {}

    def prefix(self, ontology: str) -> str | None:
        if ontology not in self._prefix:
            try:
                cfg = self.t.ols4_ontology(ontology).get("config") or {}
            except TransportError as exc:
                if _is_404(exc):
                    raise NoSuchOntology(ontology) from exc
                raise Unavailable(str(exc)) from exc
            self._prefix[ontology] = cfg.get("preferredPrefix") or None
        return self._prefix[ontology]

    def term(self, ontology: str, curie: str) -> dict | None:
        try:
            doc = self.t.ols4_term(ontology, curie)
        except TransportError as exc:
            if _is_404(exc):
                raise NoSuchOntology(ontology) from exc
            raise Unavailable(str(exc)) from exc
        if doc is None:
            return None
        names = list(doc.get("synonyms") or [])
        names += [s.get("name") for s in doc.get("obo_synonym") or [] if isinstance(s, dict)]
        return {
            "label": doc.get("label") or "",
            "synonyms": sorted({n for n in names if isinstance(n, str)}),
            "obsolete": bool(doc.get("is_obsolete")),
            "replaced_by": doc.get("term_replaced_by") or None,
            "defining": doc.get("is_defining_ontology"),
        }


# ── Shape ────────────────────────────────────────────────────────────────────


def schema() -> dict:
    return json.loads(
        resources.files("onto_query").joinpath("schemas/report.schema.json").read_text()
    )


def _where(data: Any, path: list) -> str:
    """``[2] (r3).rejected[0].curie`` for an error at ``data[2]['rejected'][0]['curie']``."""
    if not path:
        return "(file)"
    i, rest = path[0], path[1:]
    out = f"[{i}]"
    if isinstance(i, int) and isinstance(data, list) and i < len(data):
        rec = data[i]
        if isinstance(rec, dict) and isinstance(rec.get("id"), str):
            out += f" ({rec['id']})"
    return out + "".join(f"[{p}]" if isinstance(p, int) else f".{p}" for p in rest)


def _message(err) -> str:
    if err.validator == "type" and err.validator_value == "null":
        return f"must be null when unresolved is true (got {err.instance!r})"
    if err.validator == "type" and err.instance is None and "allOf" in err.absolute_schema_path:
        return "must not be null when unresolved is false"
    return err.message


def validate(data: Any) -> list[str]:
    """Schema problems, one line each, in document order. Empty when valid."""
    validator = Draft202012Validator(schema())
    errors = sorted(validator.iter_errors(data), key=lambda e: [
        (0, p, "") if isinstance(p, int) else (1, 0, str(p)) for p in e.absolute_path
    ])
    out: list[str] = []
    for e in errors:
        line = f"{_where(data, list(e.absolute_path))}: {_message(e)}"
        if line not in out:
            out.append(line)
    return out


def load(path: Path) -> Any:
    """Parse a report file. Raises ``ValueError`` on bad JSON."""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"{path}: not JSON ({exc})") from exc


# ── Terms ────────────────────────────────────────────────────────────────────


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip().casefold()


def _label_problem(at: str, curie: str, given: str, term: dict) -> str | None:
    if _norm(given) == _norm(term["label"]):
        return None
    msg = f"{at} {given!r}: {curie} is {term['label']!r}"
    if _norm(given) in {_norm(s) for s in term["synonyms"]}:
        return msg + ". That is one of its synonyms; `label` is the term's own label."
    return (msg + ". The label and the CURIE name different terms: look the term up "
            "again (`oq term <CURIE>`) and take both from the same result.")


def check(data: Any, lookup: Lookup, *, workers: int = 4) -> tuple[list[str], list[str]]:
    """``(problems, unchecked)``. Schema problems come first and stop the
    check: a report of the wrong shape can't be looked up meaningfully."""
    problems = validate(data)
    if problems:
        return problems, []

    # Everything to look up, once each.
    wanted: set[tuple[str, str]] = set()
    for rec in data:
        if rec["curie"]:
            wanted.add((rec["ontology"], rec["curie"]))
        for r in rec["rejected"]:
            wanted.add((rec["ontology"], r["curie"]))
    ontologies = sorted({rec["ontology"] for rec in data})

    def ask(fn, *args):
        try:
            return fn(*args), None
        except (Unavailable, NoSuchOntology) as exc:
            return None, exc

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        pref = dict(zip(ontologies, pool.map(lambda o: ask(lookup.prefix, o), ontologies), strict=True))
        keys = sorted(wanted)
        terms = dict(zip(keys, pool.map(lambda k: ask(lookup.term, *k), keys), strict=True))

    unchecked: list[str] = []
    bad_ontology: set[str] = set()
    for rec_i, rec in enumerate(data):
        where = _where(data, [rec_i])
        ont = rec["ontology"]
        _, ont_err = pref[ont]
        if isinstance(ont_err, NoSuchOntology):
            if ont not in bad_ontology:
                problems.append(f"{where}.ontology {ont!r} is not an ontology OLS4 holds. "
                                "Use the id you passed to `oq ... -o`, e.g. `uberon`.")
            bad_ontology.add(ont)
            continue

        def get(curie: str, ont: str = ont):
            term, err = terms[(ont, curie)]
            if err is not None:
                unchecked.append(f"{curie} in {ont}: OLS4 unreachable ({err}); "
                                 "existence and label unchecked")
                return None, False
            return term, True

        curie = rec["curie"]
        if curie:
            term, asked = get(curie)
            at = f"{where}.curie {curie}"
            if asked and term is None:
                problems.append(
                    f"{at} is not a term of {ont} (OLS4 has no such id in it). Take the "
                    "CURIE from `oq` output, never from memory.")
            elif term is not None:
                if term["obsolete"]:
                    repl = term["replaced_by"]
                    problems.append(
                        f"{at} ({term['label']}) is obsolete in {ont}"
                        + (f"; it is replaced by {repl}. Check that term instead."
                           if repl else ". Find the current term."))
                prefix, perr = pref[ont]
                own = curie.split(":", 1)[0]
                if perr is not None and term["defining"] is None:
                    unchecked.append(f"{curie} in {ont}: namespace unchecked ({perr})")
                elif term["defining"] is False or (
                        prefix and own.casefold() != prefix.casefold()):
                    problems.append(
                        f"{at} ({term['label']}) is not defined by {ont}"
                        + (f": {ont}'s own terms are {prefix}:" if prefix else "")
                        + f", and {own}: is imported from another ontology. Map to a "
                        f"{ont} term, or report the record under the ontology that "
                        "defines this one if that is the field's ontology.")
                bad = _label_problem(f"{where}.label", curie, rec["label"], term)
                if bad:
                    problems.append(bad)

        for j, r in enumerate(rec["rejected"]):
            rat = f"{where}.rejected[{j}]"
            if curie and r["curie"] == curie:
                problems.append(f"{rat}.curie {curie} is the answer itself. A rejected "
                                "rival is a different term.")
                continue
            term, asked = get(r["curie"])
            if asked and term is None:
                problems.append(f"{rat}.curie {r['curie']} is not a term of {ont} (OLS4 "
                                "has no such id in it). Name rivals from `oq` output.")
            elif term is not None and r.get("label"):
                bad = _label_problem(f"{rat}.label", r["curie"], r["label"], term)
                if bad:
                    problems.append(bad)
    return problems, unchecked
