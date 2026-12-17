# Ontology-mapping evals

These came in with the `onto-mapping` plugin and use their own harness: a
single JSON file of cases, scored by `check.py` beside them, which sees every
case. The ones a regex or tool-use grader can judge also ship with the plugin
as `claude plugin eval` cases in `plugins/onto-mapping/evals/`
([#38](https://github.com/Cellular-Semantics/atlas-skills/issues/38)); see
[Shipped cases](#shipped-cases). `check.py` runs on its own:

```
python evals/onto-mapping/check.py <run-file.json>
```

## What a report has to say

The report's shape is declared by the skill, in
`plugins/onto-mapping/skills/map-to-ontology/report.schema.json`: one object per
record, carrying the ontology and the release each backend served
(`ontology_release`) beside the term. `check.py` validates every report against
it and gives a soft warning for each departure, so drift shows without turning a
right mapping into a failure. `test_report_schema.py` keeps the schema in step
with `moves.py` and the skill's Report section.

The skill reports which **moves** it made and which one produced the answer.
That replaced a single `rung` integer, which stopped having a referent when the
ladder became a funnel: Find is a menu selected by the last failure signal, so
"how far up did it go" is not a question about it any more.

The move names are a closed vocabulary in `moves.py`, kept in step with the
Stage 2 section headings in `SKILL.md`. A report or a case naming a move outside
it fails loudly, because drift between the two is otherwise silent and shows up
as a case that can never pass.

```
convert · exact · stemmed · alt-names · region · common-ancestors ·
relations · outside-ubergraph
```

A case can then express things a number could not: that the location query was
the whole point (`must_use: ["region"]`), or that reaching for the graph at all
was a failure of proportion (`must_not_use`, `max_moves`). The last of those
catches a run that gets the right term for too much money, which is a real
failure mode and used to be invisible.

## Files

- `cases-core.json` — 19 cases covering the skill's general behaviour: whether
  it triggers, which moves it makes, whether it names a rival. A case's
  `plugin_eval` field says whether it also ships with the plugin.
- `plugin_cases.py` — generates `plugins/onto-mapping/evals/` from the cases
  that ship. `--check` exits 1 if the files are out of date.
- `test_plugin_cases.py` — runs the shipped graders offline against good and
  bad replies, reports, Bash calls and traces (built in Claude Code's trace
  format: one compact JSON line per message, tool output JSON-encoded inside),
  and fails if the generated files drift.
- `test_report_schema.py` — the report schema: well formed, strict where it
  says it is, and in step with the move vocabulary and SKILL.md.
- `mapping_catch_rate.py` — how much of what can go wrong in a report
  `oq check` (and so the plugin's hook) catches; pinned by
  `test_mapping_catch_rate.py`. See "The report check's catch rate" below.
- `om_benchmark.py` — the L4 benchmark: one headless run per gold record, scored
  on the term, logged to `runs/`. See "The benchmark (L4)" below;
  `test_om_benchmark.py` tests it offline.
- `gold/uberon-hdca.json` — the 42 curator-agreed Uberon answers, built from
  `docs/hdca-fetal-tissue/` by `gold/build_uberon_hdca.py`.
- `moves.py` — the move vocabulary, shared by the cases and the scorer.
- `test_check.py` — tests for the scorer. It decides whether a run passed, so a
  bug in it either passes a bad run or fails a good one, and neither announces
  itself.
- `cases-hsapdv.json` — 32 developmental-stage cases, every input string taken
  verbatim from the HDCA `071_ontology_mapping` worktable. **Proposed, not yet
  blessed.**
- `cases-hsapdv.md` — the same 32 cases as a review document, with the
  reasoning for each expected answer spelled out. Read this one first.
- `verify-hsapdv-claims.py` — checks every HsapDv CURIE, ID:label pair, label
  phrase and interval number asserted in the skill text and the cases against
  the live ontology. Run it after editing `references/hsapdv.md`, after an
  HsapDv release, or whenever `oq release -o hsapdv` reports a move.

```
python evals/onto-mapping/verify-hsapdv-claims.py            # live Ubergraph
python evals/onto-mapping/verify-hsapdv-claims.py --offline  # cached
```

Needs an interpreter with CA certificates; Homebrew's python3 fails TLS here.

The EHDAA2 stage-bracket investigation that lived here has been withdrawn and
moved to `docs/archive/ehdaa2-investigation/` — record, not guidance. See its
README for why, and `docs/uberon-developmental-survey-brief.md` for what
replaces it.

## Shipped cases

`plugin_cases.py` writes them from `cases-core.json`, so there is one source of
truth. Regenerate after editing a case: `python3 evals/onto-mapping/plugin_cases.py`.

- **smoke (4):** `one-annotation-short-path`, `cortex-with-region`,
  `short-path-must-not-fire-on-an-ambiguous-string`, `stage-weeks`.
- **behaviour (6):** `spine-thoracic`, `frontal-bone-narrow-only`,
  `ehdaa2-outside-ubergraph`, `cornea-conjunctiva`, `unrelated-pair`,
  `grain-prefer-the-sexed-term-when-subsumed`.
- **check.py only**, because a regex cannot grade them:
  - `skin`, `grain-score-must-not-decide-across-branches`: the rival to name
    comes from the accepted set itself, so repeating the answer looks the same
    as naming the other candidate. These are about reasoning.
  - `go-mixture`, `muscle`: need a judgement (acknowledging the band, choosing
    a sense).
  - `reproductive-tract`: the point is the `alt-names` move, which leaves no
    trace in a tool call.
  - `cells-in-retina`, `cells-to-structure`, `trivial-exact`,
    `short-path-must-not-fire-when-context-discriminates`: gradable, left out to
    keep the shipped suite near ten cases. `trivial-exact` also says "one exact
    probe and one term lookup", which the newer short-path rule contradicts.
  - `cases-hsapdv.json`: not yet blessed.

`cortex-no-context` was removed: it had the same record and expected result as
`short-path-must-not-fire-on-an-ambiguous-string`.

How a field becomes a grader is in the docstring of `plugin_cases.py`. In short:
the answer is read from a last reply line, `ANSWER: <CURIE>`; moves are read
from the session's `oq` calls (patterns in `moves.PATTERNS`), except `convert`
and `alt-names`, which leave no trace and are read from `moves_used` in the
report; `must_mention` is a case-insensitive regex on the report. A
`must_mention` is a soft note in `check.py` but counts toward the score in
`claude plugin eval`. `answered_by_any_of` and `max_moves` are not carried over.

## The report check's catch rate

```sh
packages/onto-query/.venv/bin/python evals/onto-mapping/mapping_catch_rate.py
```

Offline and free; `test_mapping_catch_rate.py` pins it (it needs onto-query
installed, so CI runs it in the shared env). The plugin's hook runs `oq check`
on every `*.mapping.json` written; this measures that check. A clean report of
six records (Uberon and HsapDv, resolved and unresolved, rivals with and without
labels) is checked against a fixed world (what OLS4 says about each CURIE), then
each mutation class is applied to every record it fits:

| Group | Classes | Result |
|---|---|---|
| catchable | made-up CURIE; a CURIE one digit off with the label kept; another term's label; a synonym as the label; the input's wording as the label; a term imported into the ontology (CL in Uberon); a term of another ontology; an obsolete term; an unknown ontology; a rival made up, mislabelled, or the answer itself; and shape: resolved without a CURIE, unresolved with one, a CURIE as an IRI, a confidence field, an unknown move, no release | **18/18 classes at 100%** |
| control | unmutated, a label in another case or with extra spaces, a reworded judgement line, rivals without labels, an imported or obsolete rival | 0% flagged |
| not catchable | a real, current term of the right ontology with its own label that is the wrong sense or grain (cerebral cortex for kidney, the 8th week for the 9th), or far too general (`anatomical entity`) | 0%, as stated |

Each lookup class is also checked to be caught by its own problem and only
that one, so no catch is another check doing its job (a CURIE swapped onto the
rival's term drops that rival first, or "rival is the answer" would catch it).

What the check cannot do is the skill's judgement: the not-catchable row is the
same failure the smoke cases and the batch harness measure.

## The benchmark (L4)

```sh
python3 evals/onto-mapping/om_benchmark.py --model sonnet -j 6      # all 42, about $4-6
python3 evals/onto-mapping/om_benchmark.py --model sonnet --case 'U01*'
python3 evals/onto-mapping/om_benchmark.py --dry-run                 # the prompts
```

L2 asks whether the skill follows its method on hand-picked traps; this asks
how often its answer is right on real records. One `claude -p` run per record,
with the working tree's plugin (`--plugin-dir`, hooks included) in an empty
temporary directory, user settings and MCP servers left out. A run whose tool
calls touch the gold or the corpus is voided. The plugin's onto-query pin has
to be released.

**Gold.** `gold/uberon-hdca.json`: the 42 of the 49 records in
`docs/hdca-fetal-tissue/results-opus-scored.xls` a curator agreed with (`agree`
1), each with its record verbatim from `review-sheet.tsv`. One (U043) is gold
*unresolved*. Its limits are in the file: one curator agreeing with one model's
answer, with no alternatives recorded, so a score is a lower bound; not a sample
of the 181 descriptions; and the agreement was with Opus's answers. Rebuild with
`uv run --with xlrd python3 evals/onto-mapping/gold/build_uberon_hdca.py`.

**Scoring.** The report's `curie` against the gold, as one of `correct`,
`wrong`, `unresolved_but_gold_answers`, `answered_but_gold_unresolved` or
`correctly_unresolved`. Accuracy counts the first and last. Alongside: precision
of the answers it gave, whether a rival was named, the report's shape, records
whose `ANSWER:` line disagrees with the report, and runs that never called `oq`.
The reasoning is not scored.

**Run log.** `runs/`, one file per run, never overwritten; `runs/README.md` is
generated. The first full run of a set, tier and model is its frozen baseline,
and a later full run prints the cases whose outcome changed.
`test_om_benchmark.py` re-scores the baseline from its own reports against
today's gold and scoring and pins the result, as gene-identity does for gic.
The gold's sources are pinned by sha256 in `gold/PROVENANCE.json`.

**Sonnet baseline (2026-12-17, plugin 0.7.0, onto-query 0.5.0, $4.53).** 38/42
(0.905): 37 terms right and U043 correctly unresolved, no voided runs or errors,
every run called `oq`, every report valid, a rival named in 23 of 42. The four
misses:

| Record | Input | Gold | Sonnet | Read |
|---|---|---|---|---|
| U081 | `28 (right leg)` | right hindlimb | hindlimb | a skill miss: SKILL.md keeps side where the record states it |
| U047 | extragonadal, upper tract, female | Mullerian duct | female reproductive system | contestable; it rejected Mullerian duct as more specific than the record says, and the curator's note expects this to be pinned down further |
| U067 | `16 (liver to posterior, right)` | trunk | liver | contestable; the curator's note asks whether these segments should be flagged as not cleanly mappable; no rival named |
| U102 | `fallopian tube \| uterus \| cervix \| vagina` | oviduct | female reproductive system | the gold is worth a second look: oviduct is one of the four organs |

So 0.905 is a lower bound, as the gold says of itself; U047, U067 and U102 are
for the curator.

## Two layers, both required

`packages/onto-query/tests` pins the query layer: the JSON envelope, the
guards, the promise that nothing scores or selects. These evals pin the
*skill's* behaviour — triggering, sequencing, interpretation, and whether the
report says the things that make an answer auditable. Neither substitutes for
the other.
