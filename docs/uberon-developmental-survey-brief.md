# Brief: survey Uberon's developmental vocabulary

Starting document for a parallel session. Written so it can be picked up cold.

An addendum below (added 2026-10-07) adds a sixth question, revises question
2's answer, and carries measured numbers with a script behind them. Read the
main brief first; the addendum assumes it.

**If you only want the conclusions, read `## Proposal`.** It carries the four
decisions for the HDCA document and the Uberon fix set; everything before it is
the working that produced them. Two data files come out of it:
`docs/uberon-start-bound-fixes.tsv` (316 floor violations, of which 52 are
defective axioms to file upstream) and
`docs/uberon-developing-bounds.tsv` (3777 developing structures with asserted,
inferred and corrected start bounds, and both readings of the end bound).

## Why this exists

We built a route for mapping embryonic anatomy that went Uberon → EHDAA2 for a
Carnegie-stage existence bracket → back to Uberon. It works, and it is not worth
much: an independent systematic HDCA run over 38 mature terms and 167 candidates
accepted **one** substitution. 54% of candidates were out of scope because the
samples are fetal or the precursor had already closed, and 31% had no stage
evidence at all. That investigation is archived under
`docs/archive/ehdaa2-investigation/` — **record, not guidance**.

The conclusion we drew: we reached for a second ontology before establishing
what Uberon itself supports. This survey fixes that order. **Uberon only.**

## What is already known — do not re-derive

**Backend mechanics.** Ubergraph holds three named graphs and the distinction
matters more than anything else here:

| graph | contains |
|---|---|
| `http://reasoner.renci.org/nonredundant` | **direct** asserted edges — this is what "direct `develops_from`" means |
| `http://reasoner.renci.org/redundant` | full transitive closure, including subsumption ancestors of relation targets, so it is noisy |
| `http://reasoner.renci.org/ontology` | OWL axioms as restrictions; a plain triple pattern returns **nothing** |

`oq relations` always answers from `redundant` and has no flag to change it; read
the first hop from `oq term` instead. `UBERON:0002240 develops_from` returns 1
term from `nonredundant` and 29 from `redundant`.

**Scale, measured 2026-10-07 against Uberon 2026-06-19:**

| | n |
|---|---|
| terms under `UBERON:0005423` developing anatomical structure (union with embryonic/presumptive structure) | 613 |
| of those, with a **direct** `develops_from` | 151 (25%) |
| terms named with a precursor pattern (`X primordium`, `X bud`, `presumptive X`, `future X`, `X anlage`, `developing X`, `X rudiment`) | 247 |

Note those two populations are **not** the same set, and reconciling them is one
of the survey's jobs — a term can be a developing structure without a precursor
name, and vice versa.

**Uberon's stage axioms are probably too weak to use.** Thousands of terms carry
`existence starts during or after` / `ends during or before`, but against
species-neutral life-cycle classes, and the commonest bounds are near-vacuous:

```
3348  starts during or after  gastrula stage
2253  starts during or after  neurula stage
2069  starts during or after  organogenesis stage
1716  ends during or before   post-embryonic stage
```

"Starts after gastrula stage" is true of almost everything. **Quantifying how
weak these are is a core deliverable**, because it is the evidence that decides
whether round two is needed at all.

**Naming is not reliable.** Only 9 of 39 `future X` terms carry the
`presumptive X` spelling as an exact synonym, and 9 of 44 the reverse. Generate
name variants; do not expect the ontology's synonyms to bridge them.

## Questions to answer

1. **What is the developmental vocabulary?** Reconcile the 613 structural
   population with the 247 naming population. How many terms are in one and not
   the other, and what does each exclusion look like? A term named
   `X primordium` that is not under `developing anatomical structure` is either
   a classification gap or a naming accident, and which it is matters.

2. **How informative are the stage bounds, term by term?** For each term with an
   existence bound, how far down the life-cycle hierarchy does the bound reach?
   A bound of `gastrula stage` carries no information; one of
   `organogenesis stage` carries a little. Produce a distribution, not a count.
   **This is the question that decides whether we need another ontology.**

3. **How well connected is `develops_from`?** 151 of 613 have a direct outward
   edge. The more useful question is the reverse: how many **mature** terms have
   a direct `develops_from` pointing at a developing structure? That is the
   relation an annotator's mature organ name has to traverse. Document the
   mature side first, then intersect with the 613 — that intersection is the set
   where this approach can work at all.

4. **Where are the holes?** Which common adult organs have no reachable
   developmental precursor in Uberon? Name them; that list is the honest
   statement of the method's ceiling.

5. **Which other relations carry developmental meaning?** `develops_from` is not
   the only one — `RO:0002207` develops from part of, `RO:0002225` develops from
   part of, `RO:0002254` has developmental contribution from,
   `has potential to develop into`, and `part_of` all did work in the archived
   investigation. One case there had **no** `develops_from` at all and the
   relation was carried by `part_of`. Survey which relations actually bear the
   load.

## Deliverable

A reference document under
`plugins/onto-mapping/skills/map-to-ontology/references/`, plus whatever
scripts produce its numbers. Shape it as findings first and advice second — the
archived document failed partly by being advice built on one worked example.

Every number in it should be reproducible by a committed script. Separate
**verified** facts from **judged** ones explicitly; conflating them is how the
last attempt overstated itself.

## Addendum: querying forwards, and a tighter reading of the stage bounds

Added 2026-10-07, **substantially corrected 2026-10-08** — see the correction
notice at the head of section C, which invalidates several claims made below it
before that date. Two changes of direction. Everything in this section is
reproducible by `docs/scripts/probe-uberon-stage-bounds.py` (`uv run` it, no
arguments), measured against Uberon as served by Ubergraph on 2026-10-07.
Numbers below are **verified**; the paragraphs marked *Judgement* are not.

### A. Run the query forwards, not backwards

Questions 3 and 4 above assume the annotator holds a mature organ name and
needs its precursor. That is the harder direction and it is not the only one.
The commoner situation in an atlas is the reverse: the author has written a
developmental term — `metanephric mesenchyme`, `lung bud`, `Mullerian duct` —
and what we need is the mature structure it corresponds to, so the sample can
be placed against adult reference anatomy.

Measured over **direct** Uberon-to-Uberon `develops_from` edges in the
`nonredundant` graph (1333 edges):

| | n |
|---|---|
| terms with ≥1 direct successor — the forward query has something to return | **903** |
| terms with ≥1 direct precursor — the backward query has something to return | 1255 |
| of the 903, successor fan-out of exactly 1 | 711 (79%) |
| of the 903, resolving by transitive closure to exactly **one** terminal term | **663 (73%)** |

A *terminal* here is a term reachable by `develops_from` that has no outgoing
`develops_from` of its own — the operational stand-in for "mature equivalent".
Chains are short: 607 of the 903 reach a terminal in one hop and the deepest is
seven.

So the forward query is far better behaved than the backward one. Three
quarters of the time it returns a single answer, which is a usable mapping
rather than a candidate list needing adjudication. This deserves its own
question:

6. **Does developmental → mature work as a primary route?** Characterise the
   663 single-terminal cases: are the terminals actually mature structures, or
   are some of them simply terms nobody has extended yet? Characterise the
   240 multi-terminal cases: is the fan genuine developmental potency
   (`Mullerian duct` → fallopian tube, upper vagina, …, which is correct) or
   missing intermediate terms? Those two failure modes need different fixes and
   the ratio decides which is worth having.

*Judgement*: "terminal" is a graph property standing in for a biological one,
and the substitution will be wrong somewhere. A term can be terminal because it
is mature, or because the ontology stops there. Question 6 is partly about
measuring how often the second applies. Do not treat the 663 as 663 validated
mappings.

### B. The tighter reading, and what actually breaks it

The brief above dismissed the existence bounds as near-vacuous on the strength
of the commonest targets. That reading is too generous to the ontology in one
respect and too harsh in another, and both corrections matter.

**Too generous: there is no stage ordering to compute a "tightest" bound from.**
A term carries not one start bound but several — of the 4521 Uberon terms with
a life-cycle-stage start bound, only 689 have exactly one, and 663 carry seven.
The natural tight reading is "the start is at or after the *latest* of them",
which needs the stages ordered in time. Uberon does not order them. Across all
life cycle stages there are 40 `precedes`/`immediately preceded by` edges, and
**exactly one** of those relates two embryonic sub-stages (`cleavage stage`
immediately preceded by `zygote stage`). Blastula, gastrula, neurula and
organogenesis are mutually unordered; they are related only by `part_of
embryo stage`. Any tight reading therefore depends on an ordering we supply
ourselves. That is cheap — about twenty-five classes, written out at the top of
the probe script — but it is **our assertion, not the ontology's**, and anything
built on it has to say so.

**Too harsh: with an ordering supplied, the bounds do separate terms.**
Tightest start bound, per term, taking the latest under that hand ordering:

| tightest start bound | n |
|---|---|
| organogenesis stage | 2040 |
| neurula stage | 1345 |
| gastrula stage | 596 |
| blastula stage | 218 |
| zygote stage | 212 |
| larval stage | 39 |
| post-juvenile adult stage | 26 |
| late embryonic stage | 15 |
| *everything else* | 30 |

and tightest end bound, taking the earliest:

| tightest end bound | n |
|---|---|
| post-embryonic stage | 1613 |
| embryo stage | 158 |
| death stage | 86 |
| gastrula stage | 18 |
| late embryonic stage | 17 |
| post-juvenile adult stage | 16 |
| blastula stage | 12 |
| larval stage | 6 |

This refines question 2's answer rather than changing it. 87 terms have a start
bound tighter than organogenesis, but only 15 of those are *embryonic* (late
embryonic stage); the rest are post-embryonic. Within the embryonic period the
vocabulary bottoms out at organogenesis stage and there is no fetal class in
use at all. **The embryonic/fetal separation question 2 was set to decide is
unanswerable from Uberon's start bounds, under any reading.** By the brief's own
rule that is the round-two trigger, and EMAPA is the partner.

The **end** bounds are where the tight reading pays. 205 terms close at or
before the end of the embryonic period — a genuinely informative statement, and
the one an annotator most needs, because it says this structure cannot be what
a postnatal sample is showing. Intersected with the forward query: 53 of those
205 have a direct `develops_from` successor, 38 with fan-out one. These are
clean transient-precursor → mature pairs:

```
embryonic cloaca      [ends by embryo stage]  -> rectal diverticulum
stomodeum             [ends by embryo stage]  -> Rathke's pouch
proctodeum            [ends by embryo stage]  -> anus
ductus venosus        [ends by embryo stage]  -> ligamentum venosum
primitive knot        [ends by gastrula stage] -> axial hypoblast
```

### C. The tight reading is unsound as stated, and the repair is a better query

> **Correction, 2026-10-08.** Everything in sections A–C originally read
> existence bounds from Ubergraph's `nonredundant` graph only. That was wrong.
> A bound on a class constrains every subclass — if no `cartilage element`
> exists before organogenesis then no `arytenoid cartilage` does either — and
> Ubergraph has already materialised that inference in the `redundant` graph.
> Reading it changes the coverage figures by an order of magnitude:
>
> | | nonredundant | redundant |
> |---|---:|---:|
> | terms with a start bound | 4521 | **14613** |
> | terms with an end bound | 1926 | **14875** |
> | of the 1802 terms in the `develops_from` graph, bounded | 669 | **1785** |
>
> The inference is sound in the obvious direction and measurably so: across all
> 4521 asserted start bounds, not one inferred start is earlier; across all 1926
> asserted end bounds, not one inferred end is later. 1843 terms get a *tighter*
> start than they assert, and 30 a tighter end.
>
> Two roots must be filtered out first. `life cycle` and `life cycle stage` sit
> at the top of the stage hierarchy, and the closure generalises targets all the
> way up, so they appear on nearly everything and mean nothing. Counting them as
> coverage inflates it badly; the figures above exclude them.
>
> **What this retracts:** the claim that 63% of the `develops_from` graph has no
> start bound, and the paragraph calling that "the real size of the problem".
> Only 17 of 1802 genuinely lack one. The bounds were there by inheritance; I was
> reading the wrong graph.
>
> **What survives:** the monotonicity violations below are real and were
> computed from asserted bounds, which is the right source for that test — the
> question was whether curators assert tight bounds, and they do not. The
> definitional floor rules survive and are now checked against what Uberon
> entails rather than what it asserts.

`existence starts during or after S` is a lower bound on the start. Reading it
as "starts at S" treats a lower bound as an equality. That is testable against
`develops_from`, because a successor cannot start before its precursor.

Of the 1333 asserted edges, 336 have a tight start bound at both ends. Under the
literal tight reading: 91 successors are strictly later than their precursor,
217 are equal, and **28 are strictly earlier** — impossible if the reading were
sound.

```
retina            (neurula stage)  develops_from  optic cup          (organogenesis stage)
forebrain         (gastrula stage) develops_from  anterior neural tube (organogenesis stage)
gallbladder       (gastrula stage) develops_from  gallbladder primordium (organogenesis stage)
urinary bladder   (gastrula stage) develops_from  primitive urogenital sinus (organogenesis stage)
```

*Judgement.* These are curation errors — not because any single axiom is false,
but because the set is arbitrary. Whichever bound a curator reached for, mostly
a trivially true one, with no convention saying it should be the tightest known.
The annotations are not wrong, they are uninformative, and 28 edges where the
precursor is bounded more tightly than the thing it gives rise to is what that
looks like from outside. An agent cannot tell an arbitrary lower bound from a
considered one by reading it.

The repair is to stop reading a bound as a value and start using it as a
constraint that propagates. Two propagations apply, and the correction above
means they are very unequal in value:

- **Down `subClassOf`** — X ⊑ Y means every X is a Y, so Y's start and end bounds
  both constrain X. Ubergraph computes this, and it supplies essentially all the
  coverage: 14613 start bounds against 4521 asserted.
- **Along `develops_from`** — `M develops_from D` entails `start(M) ≥ start(D)`,
  which Uberon asserts nowhere and no reasoner derives. Sound, and once the
  subclass inference is in place it adds very little: it moves 334 terms and
  gives 10 a bound they lacked, where before the correction it looked like 2264.

That gap is the lesson. The second rule looked valuable only because the first
had not been applied.

### D. What this adds to the deliverable

- State the forward (developmental → mature) route as the **primary** one and
  the backward route as the fallback, with the 903/663 and 151/613 figures
  side by side as the justification.
- Commit the hand-supplied stage ordering as data, with a comment saying it is
  ours. It is a dependency of every stage claim the reference doc makes.
- Use **end** bounds, not start bounds, wherever a stage filter is wanted. Start
  bounds do not separate embryonic from fetal; end bounds separate transient
  from persistent, which is a different question but an answerable one.
- Record the 28 monotonicity violations as a worked demonstration that these
  bounds are arbitrary lower bounds rather than considered ones. An agent that
  reads `retina starts during or after neurula stage` as a statement about when
  the retina starts will be wrong, and the example instructs better than a
  sentence of prose about OWL semantics.
- Carry the propagation rule as an explicit step, not an assumption: the
  entailment is real but nothing in the stack computes it. Report what it
  yields honestly — 139 useful, 95 vacuous — so nobody mistakes a sound
  inference over arbitrary inputs for new information.
- Carry the 54-source attribution table too. It converts "the stage bounds are
  unreliable" into a short list of Uberon terms to raise upstream, starting
  with `intermediate mesoderm`.

### E. Open, and not settled here

- Both predicates also point at GO processes (`gastrulation`,
  `neural tube formation`), which this probe filters out because GO has no
  temporal ordering to exploit. Whether those targets carry information the
  stage classes do not is unchecked.
- `develops_from` is the only relation probed here. Question 5's other
  relations — `RO:0002207`, `RO:0002225`, `RO:0002254`, `part_of` — were not
  tested for monotonicity or for forward connectivity, and `part_of` carried a
  whole case in the archived work.
- Whether the 663 terminals are mature is asserted by graph shape alone and has
  not been checked against anything.

## Proposal

The sections above accumulated as the investigation went. This section is what
to *do*, split into what we ship for HDCA now and what we send upstream.

Several judgements below come from textbook embryology rather than from a tool.
That is deliberate: the alternative is treating `intermediate mesoderm starts
during or after blastula stage` as though it might be right. Where the textbook
call is not obvious it is marked, and those rows should be checked against a
source before anything is filed. Rows marked `grounding_needed=yes` in the fix
table are the ones to check.

### P1. Short term — the HDCA reference document

Five decisions. They are decisions, not findings; the findings are above.

| # | Decision | Rests on |
|---|---|---|
| 1 | **Developmental → mature is the primary route.** Given a developmental term, walk `develops_from` forwards to a terminal and return that as the mature equivalent. Mature → developmental is the fallback. | A: 903 terms have a successor, 663 (73%) resolve to exactly one terminal, max depth 7. Backwards: 151 of 613. |
| 2 | **Read both bounds from Ubergraph's `redundant` graph, never `nonredundant`.** Filter out `life cycle` and `life cycle stage` as targets; they are the roots and mean nothing. | C correction: coverage goes from 4521 to 14613 terms for starts and 1926 to 14875 for ends, soundly. Reading the asserted graph understates what Uberon knows by an order of magnitude. |
| 3 | **Do not use start bounds to separate embryonic from fetal.** They still cannot: nothing tighter than organogenesis exists in the vocabulary, inference or no inference. Use them only as a sanity floor. | B. The ceiling is the stage vocabulary's, and inference does not raise it. |
| 4 | **Use `existence ends during or before` where a stage filter is wanted.** 812 terms close by the end of the embryonic period, 426 of them with a direct `develops_from` successor. | B, with the C correction applied: 205 and 53 on asserted bounds alone. These are clean transient-precursor → mature pairs and remain the one stage signal worth surfacing. |
| 5 | **Apply our own definitional floors on top of the inferred bounds**, from the rules in P2, and record in the output that the floor is ours. Expect a small contribution: inference does most of the work. | P4: the floors move 334 terms and give 10 a bound they lacked, against 3749 bounded by inference alone. |

Carry into the document, as worked examples rather than prose: the 28
monotonicity violations (`retina` asserted looser than `optic cup`), and the
`fallopian tube → Mullerian duct → intermediate mesoderm` chain. An agent that
has seen those will not read a lower bound as an estimate.

Open for round two, not round one: the mature-side holes (question 4), the
other developmental relations (question 5), and whether the 663 terminals are
actually mature (question 6).

### P2. Long term — Uberon

**The root cause is a missing convention, not 55 bad axioms.** Nothing in
Uberon says that an asserted `existence starts during or after` should be the
tightest bound known. Without that, a curator asserting `zygote stage` has done
nothing wrong, and a consumer cannot distinguish a considered bound from a
reflexive one. Propose the convention first; the 55 are its first output.

**Three definitional floors, as QC rules.** Each is true by construction, not by
observation, so each is mechanically checkable once implemented:

| rule | statement | why it holds |
|---|---|---|
| **G** | Nothing that develops from mesoderm, endoderm or definitive ectoderm can start before `gastrula stage`. | Gastrulation is what produces the germ layers. A derivative cannot precede its source. |
| **N** | Nothing that develops from a somite, the neural tube or neural crest can start before `neurula stage`. | Those three structures are products of neurulation. |
| **O** | Nothing named as an organ primordium, bud, placode, ridge, pre-cartilage or pre-muscle condensation can start before `organogenesis stage`. | The stage is defined by the appearance of exactly these structures. |

A fourth check is not a floor but catches the rest: **a sole bound of
`zygote stage`, `embryo stage` or `life cycle` carries no information** and
should be removed or replaced rather than left to propagate.

**The proposed fixes.** Derived mechanically by
`docs/scripts/check-definitional-floors.py`, written to
`docs/uberon-start-bound-fixes.tsv` with `--tsv`. Floors are checked against
what Uberon **entails** (the redundant graph), not merely what it asserts.
**316 terms carry an entailed start bound earlier than a floor allows**, and
the `defect_site` column splits them into two very different problems:

| defect_site | n | what it means | what to file |
|---|---:|---|---|
| `own_axiom` | **52** | the term asserts its own bound and that bound is below the floor | a correction to this term |
| `inherited_gap` | 264 | the term asserts nothing, and nothing in its ancestry asserts anything late enough | an *addition*, probably on an ancestor |

Only the 52 are wrong axioms. The 264 are an absence, and filing them as 264
separate defects would repeat the mistake of blaming leaves for an ancestor's
silence. By rule: G 118, N 99, O 99 overall; among the 52, G 16, N 5, O 31.

The highest-leverage own-axiom defects, by `blast_radius` (terms inheriting the
bound through `develops_from`):

| term | rule | asserted | floor | blast radius |
|---|---|---|---|---:|
| intermediate mesoderm | G | blastula | gastrula | 54 |
| pectoral appendage bud ectoderm | O | blastula | organogenesis | 12 |
| sclerotome | N | gastrula | neurula | 10 |
| pelvic appendage bud ectoderm | O | blastula | organogenesis | 6 |
| intraembryonic coelom | G | blastula | gastrula | 6 |
| dermomyotome | N | gastrula | neurula | 6 |
| respiratory primordium | O | gastrula | organogenesis | 6 |

Three things about how this list is built, because earlier versions were wrong
in all three:

- **Anchor on both class families.** `lateral plate mesoderm` is a subclass of
  `mesoderm-derived structure` but **not** of `mesoderm`; `intermediate
  mesoderm` is the other way round. Neither family subsumes the other, so rule G
  seeds from both — anchoring on the germ layers alone reaches 72 terms and
  misses nearly every derivative. That inconsistency is itself worth raising
  upstream, separately from the bounds.
- **Take membership from Ubergraph's `redundant` graph, not the asserted edges.**
  115984 Uberon-to-Uberon `develops_from` edges against 1333 asserted. Walking
  asserted edges reaches 1446 terms; reading the closure reaches **2315**. Every
  extra edge still says the term descends from the anchor, so the floor it
  licenses holds; spot-checked on `somite`, whose 1127 members are skeletal
  muscle, vertebrae and dermal bone with no brain, liver, lung or kidney among
  them. `--asserted-only` reverts to the narrower route for comparison.
- **Rule O reads a name, not an axiom**, so it is held to a narrower vocabulary:
  primordium, anlage, rudiment, placode, bud, pre-cartilage condensation,
  pre-muscle mass. An earlier version also matched ridge, groove, plate, cord,
  vesicle and pouch, which pulled in `supraorbital ridge`, `trochlear groove of
  talus`, `nail plate` and `taste bud`. The floors happened to be right for most
  of those, but on a rationale a curator would rightly reject. The `evidence`
  column marks the rows that rest on a name.

These are the **weakest defensible floors**, not the best guesses. Tightening
beyond the floor is a separate, hand-curated layer and needs the grounding
described in P3; do not mix the two in one submission.

**Submission order**, by return per unit of argument:

1. The convention. Everything else is an instance of it.
2. Rules G and N as QC checks, restricted to `defect_site = own_axiom` — 21
   terms, each following from the term's own
   classification or its reasoned `develops_from` closure, so each is arguable
   on the ontology's own terms without appeal to a textbook.
3. The `mesoderm` / `mesoderm-derived structure` classification split, which is
   a defect in its own right and makes any downstream check harder to write.
4. Rule O, own-axiom rows — 31 terms, resting on names. Weaker, and worth filing separately so a
   rejection there does not take G and N with it.
5. The vacuous-bound check.

### P3. Where grounding would help

The 316 rows need no grounding: each floor follows from a classification, a
`develops_from` edge or a name, and the argument is on the ontology's own terms.
Grounding is needed for the **layer above** them — the tighter, textbook floors
the rules cannot derive.

Three cases. First, terms the rules floor at gastrula or neurula where textbook
embryology says organogenesis: `mammary ridge`, `connecting stalk`,
`umbilical cord`, `intraembryonic coelom`, `tracheoesophageal fold`. Second,
terms with no floor at all because nothing classifies or names them — the
`septum transversum` and `kidney mesenchyme` class, bottoming out at zygote
stage, invisible to every rule. Third, the five insect terms, where the staging
system differs and the question is whether to touch them at all.

A Wikipedia lookup is the right tool for the first two. The claim needed is
textbook — "the septum transversum first appears in the fourth week" — not
literature, and it is exactly what a general encyclopaedia is reliable for.
Wire it in before attempting the tighter layer; it would not help with the
insect terms, which need someone who knows that staging system.

### P4. The corrected bound set

`docs/uberon-developing-bounds.tsv`, generated by
`docs/scripts/emit-corrected-bounds.py --tsv`. One row per developing structure,
with every reading of every bound kept apart so that an inherited figure is
never mistaken for a statement about the term it sits on:

| column | meaning |
|---|---|
| `start_asserted` | tightest bound asserted on the term itself (`nonredundant`) |
| `start_inferred` | tightest bound Uberon **entails**, chiefly by subclass inheritance (`redundant`) |
| `start_floor` | earliest a definitional rule allows |
| `start_corrected` | `max(inferred, floor, every precursor's corrected)` |
| `start_source` | which won — `asserted`, `inferred`, `floor`, or `inherited:<term>` |
| `end_asserted` / `end_inferred` | the same two readings for the end bound |

| | n |
|---|---:|
| population — classified developing, or in a `develops_from` chain, or carrying a floor | 3777 |
| start bound asserted on the term | 930 |
| start bound entailed by Uberon | 3749 |
| **start bound after our corrections** | **3759** |
| of those, tightened by a floor or a precursor | 334 |
| of those, gained where inference also had none | 10 |
| still nothing | 18 |
| end bound asserted on the term | 384 |
| **end bound entailed by Uberon** | **3759** |

The two italicised rows are the point, and they are chastening. Once subclass
inference is read, our definitional floors move **334** terms and rescue **10**.
Before the correction the same rules appeared to supply 2264 bounds, because
inference had not been applied and everything looked empty.

**End bounds carry no propagation of ours.** `M develops_from D` entails
`start(M) ≥ start(D)` and says nothing about where either existence ends, so
nothing is invented. The jump from 384 to 3759 is entirely Uberon's own subclass
inference, and it is where the useful signal turned out to be hiding: **812
terms close by the end of the embryonic period, 426 of them with a direct
`develops_from` successor**, against 205 and 53 computed from asserted bounds.
Decision 4 in P1 is four times stronger than it looked.

`--chains N` renders the same data as `develops_from` trees, which is how it is
worth reading:

```
caudal part of nephrogenic cord  [start gastrula stage; end embryo stage]
   metanephros  [start organogenesis stage; end post-embryonic stage]
      adult mammalian kidney  [start organogenesis stage; end post-embryonic stage]
cloaca  [start organogenesis stage; end post-embryonic stage]
   allantois  [start organogenesis stage; end embryo stage]
      chorioallantoic membrane  [start organogenesis stage; end embryo stage]
      placenta  [start organogenesis stage; end embryo stage]
      urachus  [start organogenesis stage; end post-embryonic stage]
```

Two limits to state wherever this file is used. The floors are **derived, not
curated** — each is the weakest a rule allows, and many terms deserve tighter.
And the inferred bounds are only as good as the axioms they descend from, which
is what the 52 `own_axiom` defects in P2 are about.

### P5. Do the chains make the name rule unnecessary?

No, but subclass inference shrinks its job twice over.

| | terms |
|---|---:|
| graph reach, asserted `develops_from` edges only | 1446 |
| graph reach, Ubergraph's reasoned closure | **2315** |
| matched by the organogenesis name pattern | 240 |
| name-matched with no asserted-graph route | 191 |
| name-matched with no route even under inference | 148 |
| **of those 148, now carrying an inferred start bound** | **140** |
| of those 148, now carrying an inferred end bound | 143 |

Closure over `develops_from` rescues 43 — `deltoid pre-muscle mass`,
`epibranchial placode`, `cervical vertebra pre-cartilage condensation` — which
reach an anchor through a chain nobody asserted directly.

The remaining 148 have no `develops_from` edge and no `-derived structure`
classification. But they are not unbounded, because **subclass inference reaches
them even where the develops_from graph cannot**: `arytenoid pre-cartilage
condensation` and `basioccipital pre-cartilage condensation` each come out at
start organogenesis, end embryo stage, inherited from the general
pre-cartilage-condensation class. Only 8 of the 148 are genuinely unreachable.

So the name rule's remaining job is narrow: supplying a floor where inheritance
gives one too early, and covering the 8. It is not load-bearing.

The two rules still answer different questions. The graph can never give a floor
later than neurula, because its anchors are germ layers and neural structures:
`lung bud` is an endoderm-derived structure, which floors it at gastrula, while
the name says organogenesis. Where both apply — 49 terms — the name tightens
what the graph gave.

*Judgement.* The name rule was always a proxy for missing structure, and most of
what it was proxying for turns out to be present after all, in the subclass
hierarchy rather than the develops_from graph. Keep it, scoped to the cases
above, and stop treating it as a parallel route.

## Out of scope for round one

EHDAA2, EMAPA, and any cross-species bridge. Note where you hit a wall that a
second ontology would solve, but do not reach for one.

**Trigger for round two:** if question 2 shows Uberon's bounds cannot separate
embryonic from fetal for most terms. If that is the finding, the relevant fact
from the archived work is that **EMAPA is the stronger partner, not EHDAA2** —
it is in Ubergraph with full reasoning, has 4870 terms with start bounds and
3910 with end bounds against Theiler stages running to TS28 (newborn), and
xrefs 223 of the 613 developing structures. EHDAA2 is OLS4-only, stops at CS20
(~7.5 pcw), and xrefs 176.

## Gotchas

- EHDAA2 and EMAPA xrefs on retired classes hide under a `RETIRED_` prefix;
  `crosswalk EHDAA2:0003198` returns `[]` while `RETIRED_EHDAA2:0003198` resolves.
  Worth checking whether the same applies to anything you query.
- `oq term` on an ontology Ubergraph lacks returns an empty result with **no
  warning** — it looks like a term with no axioms. See `docs/onto-query-gaps.md`.
- Ubergraph 500s and drops connections on large aggregate queries; retry with
  backoff rather than concluding the data is absent.
- `purl.obolibrary.org` 500s intermittently on OWL fetches. Same advice.
