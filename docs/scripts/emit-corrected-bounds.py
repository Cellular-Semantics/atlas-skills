# /// script
# requires-python = ">=3.11"
# dependencies = ["httpx"]
# ///
"""Emit start and end existence bounds for Uberon's developing structures, with
the definitional-floor corrections applied, in `develops_from` chain context.

Three numbers per term, kept apart on purpose:

  start_asserted   the tightest bound Uberon actually asserts, or empty
  start_floor      the earliest a definitional rule allows (see
                   check-definitional-floors.py for G / N / O)
  start_corrected  max(asserted, floor, corrected of every precursor)

`start_source` says which of the three won, so an inherited bound is never
mistaken for a statement about the term it is attached to. End bounds are
reported as asserted only: `M develops_from D` entails start(M) >= start(D) but
says nothing about where either existence ends, so there is no sound
propagation and none is invented here.

Usage:
  uv run docs/scripts/emit-corrected-bounds.py --tsv > bounds.tsv
  uv run docs/scripts/emit-corrected-bounds.py --chains [N]
"""

from __future__ import annotations

import collections
import sys

import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "floors", Path(__file__).parent / "check-definitional-floors.py"
)
floors = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(floors)

RANK = floors.RANK
UNRANK = floors.UNRANK
OBO = floors.OBO
NONRED = floors.NONRED
ENDS_BEFORE = "RO_0002497"
LIFE_CYCLE_STAGE = floors.LIFE_CYCLE_STAGE
DEVELOPING = "UBERON_0005423"  # developing anatomical structure

# For end bounds the tightest claim is the EARLIEST one, and the classes that
# subsume others are the weakest rather than the earliest.
END_RANK = dict(RANK) | {
    "embryo stage": 11.5,
    "fully formed stage": 16.5,
    "life cycle": 99.0,
}


def end_bounds(graph: str) -> dict[str, set[str]]:
    bounds, _ = floors.stage_bounds(ENDS_BEFORE, graph)
    return bounds


def build():
    # Two readings of every bound. `asserted` is what the term itself says;
    # `inferred` is what Uberon entails once a superclass's bound is applied to
    # its subclasses -- which Ubergraph has already computed, and which is where
    # most of the coverage actually lives.
    start_raw, labels = floors.start_bounds()              # redundant: inferred
    start_own, _ = floors.start_bounds(floors.NONRED)      # nonredundant
    edges, more_labels = floors.develops_from_edges()
    labels = more_labels | labels
    end_raw = end_bounds(floors.REDUNDANT)
    end_own = end_bounds(floors.NONRED)
    developing = floors.subclasses_of(DEVELOPING)

    succ: dict[str, set[str]] = collections.defaultdict(set)
    pred: dict[str, set[str]] = collections.defaultdict(set)
    for s, o in edges:
        succ[o].add(s)
        pred[s].add(o)

    start_inferred = {s: max(v, key=lambda o: RANK[o]) for s, v in start_raw.items()}
    start_asserted = {s: max(v, key=lambda o: RANK[o]) for s, v in start_own.items()}
    end_inferred = {s: min(v, key=lambda o: END_RANK[o]) for s, v in end_raw.items()}
    end_asserted = {s: min(v, key=lambda o: END_RANK[o]) for s, v in end_own.items()}

    # definitional floors, same rules as the checker
    floor: dict[str, float] = {}
    rule_of: dict[str, str] = {}

    def impose(term, value, rule):
        if value > floor.get(term, -99.0):
            floor[term] = value
            rule_of[term] = rule

    for anchor, (rule, value) in floors.ANCHORS.items():
        # Ubergraph's redundant graph already holds the reasoned develops_from
        # closure, including inferences through part_of and subsumption. Using
        # it instead of walking asserted edges raises anchor reach from 1446
        # terms to 2315.
        for term in floors.inferred_members_of(anchor) - {anchor}:
            impose(term, value, rule)
    for term, label in labels.items():
        if floors.ORGANOGENESIS_NAMES.search(label) and not floors.ORGANOGENESIS_EXCLUDE.search(label):
            impose(term, floors.ORGANOGENESIS, "O")

    # corrected = max(asserted, floor, every precursor's corrected)
    corrected: dict[str, float] = {}
    source: dict[str, str] = {}
    for t in set(start_inferred) | set(floor):
        a = RANK.get(start_inferred.get(t), -99.0)
        f = floor.get(t, -99.0)
        corrected[t] = max(a, f)
        source[t] = "floor" if f > a else (
            "asserted" if t in start_asserted and
            RANK[start_asserted[t]] == a else "inferred"
        )
    for _ in range(25):
        changed = False
        # sorted() throughout: several precursors can carry the same winning
        # rank, and without an order the one named in `start_source` varies
        # between runs. The bound never does, but the provenance must not either.
        for t in sorted(pred):
            ps = pred[t]
            for p in sorted(ps):
                if p in corrected and corrected[p] > corrected.get(t, -99.0):
                    corrected[t] = corrected[p]
                    source[t] = f"inherited:{p}"
                    changed = True
        if not changed:
            break

    return dict(
        labels=labels, developing=developing, succ=succ, pred=pred,
        start_asserted=start_asserted, start_inferred=start_inferred,
        end_asserted=end_asserted, end_inferred=end_inferred,
        floor=floor, rule_of=rule_of, corrected=corrected, source=source,
    )


def population(d) -> set[str]:
    """Developing structures: classified as such, or standing in a develops_from
    chain, or carrying a definitional floor. Stated rather than assumed because
    the three populations only partly overlap."""
    return (d["developing"] | set(d["succ"]) | set(d["pred"]) | set(d["floor"]))


def emit_tsv(d) -> None:
    lab, corrected, source = d["labels"], d["corrected"], d["source"]
    print(
        "id\tlabel\tis_developing_class\tstart_asserted\tstart_inferred\tstart_floor"
        "\tfloor_rule\tstart_corrected\tstart_source\ttightened"
        "\tend_asserted\tend_inferred\tn_precursors\tn_successors"
    )
    for t in sorted(population(d), key=lambda t: lab.get(t, t)):
        a = d["start_inferred"].get(t, "")
        c = UNRANK.get(corrected.get(t), "") if t in corrected else ""
        src = source.get(t, "")
        if src.startswith("inherited:"):
            src = f"inherited:{lab.get(src.split(':')[1], src.split(':')[1])}"
        tightened = "yes" if a and c and RANK[c] > RANK[a] else ("new" if c and not a else "")
        print(
            f"{t}\t{lab.get(t, t)}\t{'yes' if t in d['developing'] else 'no'}\t"
            f"{d['start_asserted'].get(t, '')}\t{a}\t"
            f"{UNRANK.get(d['floor'].get(t), '')}\t{d['rule_of'].get(t, '')}\t{c}\t{src}\t"
            f"{tightened}\t{d['end_asserted'].get(t, '')}\t{d['end_inferred'].get(t, '')}\t"
            f"{len(d['pred'].get(t, ()))}\t{len(d['succ'].get(t, ()))}"
        )


def emit_chains(d, limit: int) -> None:
    lab, succ, pred = d["labels"], d["succ"], d["pred"]
    nodes = set(succ) | set(pred)
    # weakly connected components over develops_from
    adj = collections.defaultdict(set)
    for a in nodes:
        for b in succ.get(a, ()):
            adj[a].add(b)
            adj[b].add(a)
    seen, comps = set(), []
    for n in nodes:
        if n in seen:
            continue
        comp, stack = set(), [n]
        while stack:
            x = stack.pop()
            if x in comp:
                continue
            comp.add(x)
            stack.extend(adj[x] - comp)
        seen |= comp
        comps.append(comp)
    comps.sort(key=len, reverse=True)

    def cell(t: str) -> str:
        a = d["start_inferred"].get(t)
        c = UNRANK.get(d["corrected"].get(t)) if t in d["corrected"] else None
        e = d["end_inferred"].get(t)
        src = d["source"].get(t, "")
        if not c:
            start = "start —"
        elif not a:
            mark = "^" if src.startswith("inherited") else "+"
            start = f"start {c}{mark}"
        elif a == c:
            start = f"start {a}"
        else:
            mark = "^" if src.startswith("inherited") else "+"
            start = f"start {a} → {c}{mark}"
        return f"{start}; end {e or '—'}"

    print("key:  + floor applied   ^ inherited from a precursor   — none\n")
    for comp in comps[:limit]:
        roots = sorted([t for t in comp if not pred.get(t)], key=lambda t: lab.get(t, t))
        print(f"── component, {len(comp)} terms ──")
        drawn = set()

        def walk(t, depth):
            if depth > 12:
                return
            pad = "   " * depth
            star = " *" if t in drawn else ""
            print(f"{pad}{lab.get(t, t)}  [{cell(t)}]{star}")
            if t in drawn:
                return
            drawn.add(t)
            for nxt in sorted(succ.get(t, ()), key=lambda x: lab.get(x, x)):
                walk(nxt, depth + 1)

        for r in roots:
            walk(r, 0)
        print()


def main() -> None:
    d = build()
    if "--tsv" in sys.argv:
        emit_tsv(d)
        return
    limit = 6
    if "--chains" in sys.argv:
        i = sys.argv.index("--chains")
        if i + 1 < len(sys.argv) and sys.argv[i + 1].isdigit():
            limit = int(sys.argv[i + 1])
    emit_chains(d, limit)


if __name__ == "__main__":
    main()
