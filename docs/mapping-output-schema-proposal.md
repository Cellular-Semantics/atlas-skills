# Proposal: a declared output schema for map-to-ontology

First step only. The schema below is for argument, not yet committed.

## What it is for

The mapping report is consumed by other things — a review sheet, `check.py`, a
curation database, the next skill in a chain. The repo rule is that anything
another skill consumes must be Declared, and this is currently undeclared: the
shape lives in a prompt and in whatever the model felt like emitting.

Declaring it also makes hooks possible. A hook cannot check identifiers it
cannot locate, so schema compliance is the precondition for hallucination
detection, not a separate nicety.

## Required is minimal, and the measurement says why

Field presence across 399 real reports:

| field | Opus (49) | Sonnet (350) |
|---|---|---|
| `why_this_not_that`, `input_read_as`, `moves_used` | 100% | 100% |
| `answered_by` | 94% | 99% |
| `curie` / `label` | 86% | 91% |
| `unresolved` | 100% | 88% |
| `rejected` | 100% | **53%** |
| `unaccounted` | 73% | 28% |
| `validators_flagged` | 18% | 19% |

So **required** is only:

- `record_id` — what this is a mapping *of*
- `why` — one line; the exit test the skill already demands
- and the outcome: either `curie` **and** `label`, or `unresolved: true`

`rejected` is **not** required. Requiring it would fail half of Sonnet's output,
and a validator that fails half the time gets switched off. Its absence is worth
reporting as a *warning* from the hook rather than a schema violation — the
audit-trail gap is real (mean 1.5 rivals against Opus's 4.5) but it is a quality
problem, not a well-formedness one.

`additionalProperties: false`, as asked. That is what turns a typo'd key into an
error rather than silent data loss.

## The input problem

The input has no fixed shape: arbitrary keys from arbitrary submitters, across
two source columns, sometimes a study name, sometimes free text. Four options:

1. **`input` as an object** with the submitter's keys. Fails immediately:
   `additionalProperties: false` cannot coexist with unknown keys, and the two
   source columns collapse into one namespace.
2. **Verbatim string.** Self-contained but unparseable, and provenance is lost.
3. **Reference only** — `record_id` and nothing else. Smallest, but the output
   cannot be read without the source table beside it, which is exactly the
   state the review sheet was in before we pulled it together.
4. **An array of typed triples.** Proposed.

```json
"input": [
  {"source": "tissue_obs",              "key": "region", "value": "apex"},
  {"source": "publication_id",          "key": null,     "value": "bayraktar_2024_heart"}
]
```

Arbitrary keys live in *values*, so the schema stays closed. `source` keeps the
provenance distinction that mattered earlier — `tissue_obs` and
`tissue_dataset_metadata` are different claims about the same sample and must
not merge. `key` is nullable for inputs that are not key–value at all (a study
name, a free-text note).

`record_id` is still required alongside it, so a row joins back to the source
table. `input` is optional: a pipeline that always has the source table need not
carry a copy, and one that does not, can.

## The object

```jsonc
{
  "record_id":  "U002",                       // required
  "ontology":   "uberon",                     // required: which ontology was searched
  "curie":      "UBERON:0002098",             // required unless unresolved
  "label":      "apex of heart",              // required unless unresolved; the ontology's label
  "unresolved": false,                        // default false
  "why":        "...",                        // required, one line
  "input":      [ {source, key, value} ],     // optional
  "query":      "heart apex",                 // optional: the string actually searched
  "input_read_as": "...",                     // optional prose
  "moves_used": ["exact"],                    // optional, closed vocabulary
  "answered_by": "exact",                     // optional, must be in moves_used
  "rejected":   [ {curie, label, reason} ],   // optional
  "flagged":    ["..."],                      // optional: validators that flagged
  "unaccounted":["..."],                      // optional
  "unavailable":["..."]                       // optional
}
```

A file is a JSON array of these. The TSV we have been reading is a *rendering*
of it, not the artefact — nested `rejected` and `input` flatten to delimited
strings for a spreadsheet, and the JSON stays the thing hooks check.

Three renames from what the model currently emits, all to stop a name promising
more than it delivers: `unit_id` → `record_id` (it identifies a record, not a
unit of anything), `why_this_not_that` → `why` (Sonnet frequently supplies a
`why` with no rival named, and the longer name implies a contrast that may not
be there), `validators_flagged` → `flagged`.

## What the hooks then check

In the order of how much each catches, per the repo's own note:

1. **ID–label agreement.** `label` must be the ontology's label for `curie`, or
   a known synonym. Existence alone catches almost nothing: nearly every
   mistyped CURIE resolves to something. We have a worked instance —
   `UBERON:0016530` and `UBERON:0016540` differ by a digit and are
   `parietal cortex` and `occipital cortex`; the containment check passed
   identically for both and only the label would have caught it.
2. **Schema compliance.** Cheap, and the precondition for (1).
3. **Namespace constraints.** `curie` must be from `ontology`. Catches a CL term
   in a Uberon field, and cross-ontology leakage generally.
4. **Vocabulary.** `moves_used` within the closed set; `answered_by` within
   `moves_used`.
5. **Provenance.** Every `curie` in `rejected` resolves and agrees with its
   label too — a hallucinated rival is as bad as a hallucinated answer and
   nobody looks at it.

A hook cannot check whether the mapping is *right*. That is the eval's job, and
`check.py` already does it against accepted terms.

## Open questions

- **`query`**: worth requiring? It is the one field that makes a run
  reproducible, and the skill already demands the string be written down. But
  no model currently emits it, so it would have to be added to the prompt first.
- **Where the schema lives.** Beside the skill, per the default rule. It moves
  to a shared package only if a second repo needs to agree on it.
- **Severity split.** Which hook failures block a write and which only warn.
  Missing `rejected` is the obvious warn; a CURIE whose label disagrees is the
  obvious block.
