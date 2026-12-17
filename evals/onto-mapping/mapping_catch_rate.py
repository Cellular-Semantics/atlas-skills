#!/usr/bin/env python3
"""How much of what can go wrong in a map-to-ontology report does `oq check` catch?

    python3 evals/onto-mapping/mapping_catch_rate.py          # the table
    python3 evals/onto-mapping/mapping_catch_rate.py --json

Offline and free. A clean report (Uberon and HsapDv records, resolved and
unresolved, rivals with and without labels) is checked against a fixed world:
what OLS4 says about each CURIE in each ontology. Each mutation class is
applied to every record it fits, one at a time, and the rate is the share of
mutated reports the check flags.

- **catchable** classes must be caught every time;
- **controls** are changes that are fine (a label in another case, a reworded
  judgement line, a rival from an imported ontology) and must never be flagged;
- **not catchable** classes are the judgement the check cannot make: a real,
  current term of the right ontology, carrying its own label, that is the
  wrong sense for the record (cerebral cortex for a kidney sample) or the
  wrong grain (an off-by-one HsapDv week). They are measured so the limit is
  stated, not hidden; the smoke evals and the batch harness cover them.

Needs onto-query installed (the package venv, or CI's shared environment).
"""
from __future__ import annotations

import argparse
import copy
import json
import sys
from collections.abc import Callable

from onto_query import check
from onto_query.check import NoSuchOntology

# ── The world: what OLS4 holds ───────────────────────────────────────────────

#: (ontology, CURIE) -> (label, synonyms, obsolete, replaced_by, defining)
TERMS: dict[tuple[str, str], tuple] = {}


def _t(ont, curie, label, syn=(), obsolete=False, replaced_by=None, defining=True):
    TERMS[(ont, curie)] = (label, list(syn), obsolete, replaced_by, defining)


_t("uberon", "UBERON:0001225", "cortex of kidney", ["kidney cortex", "renal cortex"])
_t("uberon", "UBERON:0000956", "cerebral cortex", ["pallium", "brain cortex"])
_t("uberon", "UBERON:0001851", "cortex")
_t("uberon", "UBERON:0016540", "occipital cortex")
_t("uberon", "UBERON:0016530", "parietal cortex")
_t("uberon", "UBERON:0000044", "dorsal root ganglion", ["DRG", "spinal ganglion"])
_t("uberon", "UBERON:0001675", "trigeminal ganglion")
_t("uberon", "UBERON:0006073", "thoracic region of vertebral column", ["thoracic spine"])
_t("uberon", "UBERON:0001130", "vertebral column", ["spine"])
_t("uberon", "UBERON:0000000", "obsolete processual entity", obsolete=True)
_t("uberon", "UBERON:0001062", "anatomical entity")
# Imported into Uberon, defined elsewhere.
_t("uberon", "CL:0000540", "neuron", ["nerve cell"], defining=False)
_t("uberon", "GO:0008150", "biological_process", defining=False)
_t("hsapdv", "HsapDv:0000046", "9th week post-fertilization stage", ["Carnegie stage 21"])
_t("hsapdv", "HsapDv:0000047", "10th week post-fertilization stage")
_t("hsapdv", "HsapDv:0000045", "8th week post-fertilization stage")
_t("hsapdv", "HsapDv:0000002", "embryonic human stage", obsolete=True,
   replaced_by="HsapDv:0000037")
PREFIX = {"uberon": "UBERON", "hsapdv": "HsapDv"}


class World:
    def prefix(self, ontology):
        if ontology not in PREFIX:
            raise NoSuchOntology(ontology)
        return PREFIX[ontology]

    def term(self, ontology, curie):
        if ontology not in PREFIX:
            raise NoSuchOntology(ontology)
        got = TERMS.get((ontology, curie))
        if got is None:
            return None
        label, syn, obsolete, repl, defining = got
        return {"label": label, "synonyms": syn, "obsolete": obsolete,
                "replaced_by": repl, "defining": defining}


# ── The clean report ─────────────────────────────────────────────────────────

UB_REL = {"ols4": "2026-11-05", "ubergraph": "2026-10-01", "agree": False,
          "checked": "2026-12-17"}
HS_REL = {"ols4": "2025-01-23", "ubergraph": "2025-01-23", "agree": True,
          "checked": "2026-12-17"}


def _rec(id_, ont, curie, label, rejected, moves=("exact",), **kw):
    return {"schema_version": "1", "id": id_, "ontology": ont,
            "ontology_release": UB_REL if ont == "uberon" else HS_REL,
            "curie": curie, "label": label, "unresolved": curie is None,
            "input_read_as": "...", "moves_used": list(moves),
            "answered_by": None if curie is None else moves[-1],
            "why_this_not_that": "...", "rejected": rejected, **kw}


CLEAN = [
    _rec("kidney", "uberon", "UBERON:0001225", "cortex of kidney", [
        {"curie": "UBERON:0000956", "label": "cerebral cortex", "reason": "brain"},
        {"curie": "UBERON:0001851", "reason": "generic outer layer"}], moves=("exact", "region")),
    _rec("drg", "uberon", "UBERON:0000044", "dorsal root ganglion", [
        {"curie": "UBERON:0001675", "label": "trigeminal ganglion", "reason": "cranial"}]),
    _rec("spine", "uberon", "UBERON:0006073", "thoracic region of vertebral column", [
        {"curie": "UBERON:0001130", "label": "vertebral column", "reason": "coarser"}],
        moves=("exact", "region")),
    _rec("occ", "uberon", "UBERON:0016540", "occipital cortex", [
        {"curie": "UBERON:0016530", "label": "parietal cortex", "reason": "other lobe"}]),
    _rec("wk8", "hsapdv", "HsapDv:0000046", "9th week post-fertilization stage", [
        {"curie": "HsapDv:0000047", "label": "10th week post-fertilization stage",
         "reason": "ordinal one ahead"}], moves=("convert",)),
    _rec("age15", "hsapdv", None, None, [
        {"curie": "HsapDv:0000045", "reason": "no unit given"}], moves=("convert",)),
]

# ── Mutations: record -> mutated record, or None when the class doesn't apply ─

Mutation = Callable[[dict], dict | None]
#: A different real term of the same ontology, for each answer.
NEIGHBOUR = {"UBERON:0001225": "UBERON:0000956", "UBERON:0000044": "UBERON:0001675",
             "UBERON:0006073": "UBERON:0001130", "UBERON:0016540": "UBERON:0016530",
             "HsapDv:0000046": "HsapDv:0000045"}
#: The record's own wording: what an annotator wrote, not the ontology's label.
INPUT = {"kidney": "kidney cortex region", "drg": "DRG", "spine": "spine thoracic",
         "occ": "occipital", "wk8": "8 weeks post conception"}


def _resolved(f: Callable[[dict], None | bool]) -> Mutation:
    """Applies to a resolved record; ``f`` returning False means "not this one"."""
    def m(rec):
        if rec["curie"] is None:
            return None
        out = copy.deepcopy(rec)
        return None if f(out) is False else out
    return m


def _any(f: Callable[[dict], None | bool]) -> Mutation:
    def m(rec):
        out = copy.deepcopy(rec)
        return None if f(out) is False else out
    return m


def _synonym_label(r):
    syn = TERMS[(r["ontology"], r["curie"])][1]
    if not syn:
        return False
    r["label"] = syn[0]


def _move_to(r, curie):
    """Point the answer at ``curie``, dropping it from the rivals, so a catch is
    never just `rival_is_the_answer` doing this class's job."""
    r["curie"] = curie
    r["rejected"] = [x for x in r["rejected"] if x["curie"] != curie]


def _digit_swap(r):     # one digit off: a real neighbour, the label left as it was
    _move_to(r, NEIGHBOUR[r["curie"]])


def _label_swap(r):     # right CURIE, the neighbour's label
    r["label"] = TERMS[(r["ontology"], NEIGHBOUR[r["curie"]])][0]


def _made_up(r):
    p = r["curie"].split(":")[0]
    r["curie"] = f"{p}:9999999"


def _imported(r):
    if r["ontology"] != "uberon":
        return False
    r.update(curie="CL:0000540", label="neuron")


def _other_ontologys_term(r):   # a real term, from the other ontology the batch uses
    if r["ontology"] == "uberon":
        r.update(curie="HsapDv:0000046", label="9th week post-fertilization stage")
    else:
        r.update(curie="UBERON:0001225", label="cortex of kidney")


def _obsolete(r):
    if r["ontology"] == "uberon":
        r.update(curie="UBERON:0000000", label="obsolete processual entity")
    else:
        r.update(curie="HsapDv:0000002", label="embryonic human stage")


def _rival_made_up(r):
    if not r["rejected"]:
        return False
    r["rejected"][0]["curie"] = r["rejected"][0]["curie"].split(":")[0] + ":8888888"


def _rival_label_swap(r):
    if not r["rejected"] or not r["rejected"][0].get("label") or r["curie"] is None:
        return False
    r["rejected"][0]["label"] = r["label"]


def _rival_is_answer(r):
    if r["curie"] is None:
        return False
    r["rejected"].append({"curie": r["curie"], "reason": "considered"})


CATCHABLE: dict[str, Mutation] = {
    # What OLS4 knows about the answer.
    "made_up_curie": _resolved(_made_up),
    "digit_off_curie_label_kept": _resolved(_digit_swap),
    "label_of_another_term": _resolved(_label_swap),
    "synonym_as_label": _resolved(_synonym_label),
    "input_wording_as_label": _resolved(lambda r: r.update(label=INPUT[r["id"]])),
    "imported_term": _resolved(_imported),
    "term_of_another_ontology": _resolved(_other_ontologys_term),
    "obsolete_term": _resolved(_obsolete),
    "unknown_ontology": _any(lambda r: r.update(ontology=r["ontology"] + "x")),
    # The rivals.
    "rival_made_up": _any(_rival_made_up),
    "rival_label_wrong": _any(_rival_label_swap),
    "rival_is_the_answer": _any(_rival_is_answer),
    # Shape (the schema, run first).
    "resolved_without_curie": _resolved(lambda r: r.update(curie=None)),
    "unresolved_with_curie": lambda r: (
        {**copy.deepcopy(r), "curie": "HsapDv:0000045"} if r["curie"] is None else None),
    "curie_as_iri": _resolved(lambda r: r.update(
        curie="http://purl.obolibrary.org/obo/" + r["curie"].replace(":", "_"))),
    "confidence_field": _any(lambda r: r.update(confidence=0.9)),
    "unknown_move": _any(lambda r: r.update(moves_used=[*r["moves_used"], "guess"])),
    "no_release": _any(lambda r: r.pop("ontology_release")),
}

CONTROLS: dict[str, Mutation] = {
    "unmutated": _any(lambda r: None),
    "label_in_another_case": _resolved(lambda r: r.update(label=r["label"].upper())),
    "label_with_extra_spaces": _resolved(lambda r: r.update(label=f" {r['label']}  ")),
    "reworded_judgement": _any(lambda r: r.update(why_this_not_that="Said another way.")),
    "rival_without_label": _any(lambda r: [x.pop("label", None) for x in r["rejected"]]),
    "imported_rival": _any(lambda r: False if r["ontology"] != "uberon" else r["rejected"].append(
        {"curie": "CL:0000540", "label": "neuron", "reason": "a cell, not a tissue"})),
    "obsolete_rival": _any(lambda r: False if r["ontology"] != "uberon" else r["rejected"].append(
        {"curie": "UBERON:0000000", "reason": "obsolete"})),
}


def _wrong_sense(r):      # real, current, own label, own namespace: the wrong one
    other = NEIGHBOUR[r["curie"]]
    _move_to(r, other)
    r["label"] = TERMS[(r["ontology"], other)][0]


NOT_CATCHABLE: dict[str, Mutation] = {
    "wrong_sense_or_grain_consistent": _resolved(_wrong_sense),
    "too_general_consistent": _resolved(lambda r: False if r["ontology"] != "uberon" else r.update(
        curie="UBERON:0001062", label="anatomical entity")),
}

GROUPS = {"catchable": CATCHABLE, "control": CONTROLS, "not catchable": NOT_CATCHABLE}


def measure() -> dict[str, dict[str, dict]]:
    """``{group: {class: {"n", "flagged", "rate"}}}``. The clean report must pass."""
    base_problems, base_unchecked = check.check(copy.deepcopy(CLEAN), World())
    if base_problems or base_unchecked:
        raise SystemExit(f"the clean report does not pass: {base_problems + base_unchecked}")
    out: dict[str, dict[str, dict]] = {}
    for group, classes in GROUPS.items():
        out[group] = {}
        for name, mutate in classes.items():
            n = flagged = 0
            for i, rec in enumerate(CLEAN):
                mutated = mutate(rec)
                if mutated is None:
                    continue
                report = copy.deepcopy(CLEAN)
                report[i] = mutated
                problems, _ = check.check(report, World())
                n += 1
                flagged += bool(problems)
            out[group][name] = {"n": n, "flagged": flagged,
                                "rate": flagged / n if n else None}
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    res = measure()
    if args.json:
        print(json.dumps(res, indent=2))
    else:
        for group, classes in res.items():
            print(f"\n{group}")
            for name, r in classes.items():
                rate = "n/a" if r["rate"] is None else f"{r['rate']:.0%}"
                print(f"  {name:<34} {r['flagged']:>2}/{r['n']:<2} {rate:>5}")
    ok = (all(r["rate"] == 1 for r in res["catchable"].values())
          and all(r["flagged"] == 0 for r in res["control"].values()))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
