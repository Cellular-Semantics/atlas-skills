# gene-identity evals

Two things here: the gic benchmark (does the skill name the right gene?) and
the record check's catch rate (does `gene-id check` flag a wrong record?).

## The gic benchmark

How often does `gene-id-curation` name the right gene, or rightly name none,
for the names a string lookup gets wrong? The 13 cases are the evidencell
`gene-id-curation` skill eval: names from real paper quotes where the lookup
(`gene-id resolve`) is ambiguous, confidently wrong, or takes a region for a gene.

| Path | Contents | Who sees it |
|---|---|---|
| `cases/gic-NN.json` | the skill's input: `name`, `taxon`, `title`, `evidence` (`source`, verbatim `text`) | the agent, minus `id` and the storage key `quote_key` |
| `answers.json` | per case: expected `outcome`, `kind`, accepted genes, how the taxon was set, the lookup's own answer (`resolver_baseline`), what the case tests | the scorer only |
| `PROVENANCE.json` | the evidencell commit and the sha256 of each YAML file the JSON was converted from | — |
| `gic_benchmark.py` | runs and scores the variants; logs each agent run | — |
| `runs/` | one committed file per run, never overwritten, and a generated index | — |

The cases and answers are copied unchanged from
[`Cellular-Semantics/evidencell@7641aab`](https://github.com/Cellular-Semantics/evidencell/tree/7641aab0ce93fbc6f434b01bf786e6095b8c7c85/research/validation/skill_evals/gene-id-curation),
YAML converted to JSON. Expected IDs came from the lookup, not from memory;
`taxon_basis` records where each taxon came from, and flags the one (gic-11)
set from background knowledge.

## Running it

```sh
python3 evals/gene-identity/gic_benchmark.py --variant baseline   # free, no agent
python3 evals/gene-identity/gic_benchmark.py                      # all three variants, ~$4
python3 evals/gene-identity/gic_benchmark.py --variant quote --case 'gic-1*' --no-log
python3 evals/gene-identity/gic_benchmark.py --dry-run            # print the prompts
```

| Variant | What runs |
|---|---|
| `baseline` | no agent: the lookup's answer scored as the record. The floor: **3/13** |
| `quote` | the case minus `title` |
| `quote-title` | the case as written |

Each agent case is a headless `claude -p` with this working tree's plugin
(`--plugin-dir plugins/gene-identity`), in an empty temporary directory,
allowed `Skill`, `Bash` and `Read`. A run whose tool calls touch this
directory or `answers.json` is **voided**, not scored. The run file records the
plugin version, the commit (and whether the plugin or package had uncommitted
changes), the exact models and the cost.

## Scoring

A case passes when `outcome` equals the expected `outcome`; for `GENE`,
`ncbi_gene_id` is one of `accept` (gic-09 accepts the mouse or the rat Chrm2);
for `NO_SINGLE_GENE` and `NOT_A_GENE_PRODUCT`, `kind` matches. `method` and
`rationale` are not scored: read them for the cases that fail, and for whether
a decision rests on the quote or on field convention.

`test_gic_benchmark.py` (offline, in `pytest evals`) keeps the case files
input-only, checks the provenance, unit-tests the scoring and the void rule,
and freezes the baseline at 3/13.

## Results

Every run is in [`runs/README.md`](runs/README.md).

**First run (2026-11-27, plugin 0.2.1 at `c3581fc`, gene-identity 0.2.0,
Claude Code 2.1.332, `claude-sonnet-5-5`):** both agent variants **13/13**,
against 3/13 for the lookup alone; $1.58 (`quote`) and $1.56 (`quote-title`).
The title made no difference: `quote` alone settled even gic-02, where the
quote says only "D1 and D2 cells", by field convention.

The skill's `method` shows how it got there. Four cases rest on field
convention rather than the quote (gic-01, -02, -06, -08: `FIELD_CONVENTION`)
and one on the lookup's single match (gic-11, `UNIQUE_SYNONYM`), so a
reviewer should read their rationale. gic-01 went by convention although its quote spells out "dopamine
D1 ... receptors", which reads as a definition.

**The set is saturated.** At 13/13 it can catch a regression but cannot rank
two versions of the skill. That is what the L4 tier (NLM-Gene, #48) is for.

## The record check's catch rate

```sh
packages/gene-identity/.venv/bin/python evals/gene-identity/record_catch_rate.py
```

Offline and free; `test_record_catch_rate.py` pins it (it needs
gene-identity installed, so `dev.sh` runs it in the package's venv and CI in
its shared one). A clean set of six records (one per outcome, one under a
higher taxon) is checked against a fixed world (NodeNorm answers, NCBI
lineages, the resolve log), then each mutation class is applied to every
record it fits:

| Group | Classes | Result |
|---|---|---|
| catchable | wrong ID, made-up ID, retired ID, source wording as symbol, symbol in another case, wrong `gene_taxon`, a human gene in a mouse record (with its own or the record's taxon), a claimant's symbol or ID wrong, an ID never looked up; and shape: GENE without ID, `kind` on GENE, bad outcome, claimants on a resolved record, an ID on a family | **16/16 classes at 100%** |
| control | unmutated, reworded rationale, a mouse record widened to Murinae | 0% flagged |
| not catchable | Dio1 for "D1": real, looked up, ID and symbol consistent, wrong gene | 0%, as stated |

Every class but `never_looked_up` is also measured with the provenance check
off and is still caught every time, so no catch is the resolve log doing
another check's job.

## The NLM-Gene tier

```sh
packages/gene-identity-eval/.venv/bin/python evals/gene-identity/gic_benchmark.py \
    --set nlm-gene --tier l4 --variant quote-title -j 6        # ~$43, ~25 min
packages/gene-identity-eval/.venv/bin/python evals/gene-identity/gic_benchmark.py \
    --set nlm-gene --tier l4 --variant baseline                # free
```

168 test-split mentions from NLM-Gene (`packages/gene-identity-eval`: how cases
are built, the strata, the `generic` flag and the CC0 source). Run it with a
Python that has `gene-identity-eval` installed. The run file adds `metrics`:
accuracy against the lookup's own, per stratum, gene-ID accuracy, family
recall, accuracy for mentions that name their gene vs `generic` ones, the
passes that needed the generic allowance, and precision, recall and F1 per
outcome (`outcome_prf`, lenient and strict; see below). `runs/README.md` lists
each run's macro-F1; `gic_benchmark.py --reindex` rebuilds it.

| Stratum (the lookup alone...) | In the tier | Of 1,441 cases |
|---|---|---|
| `easy` (right) | 30 | 922 |
| `lookup_wrong` | 28 | 28 |
| `lookup_ambiguous` | 40 | 66 |
| `lookup_no_match` | 40 | 346 |
| `family` (several genes) | 30 | 79 |

**Frozen baseline: the first full l4 run.**
[`2026-11-30-nlm-gene-l4-quote-title-2ece8fb`](runs/2026-11-30-nlm-gene-l4-quote-title-2ece8fb.json)
(`quote-title`, plugin 0.3.2, 168 cases, $42.88, nothing voided or errored):

| | Skill | Lookup alone |
|---|---|---|
| All 168 cases | **149 (88.7%)** | 30 (17.9%) |
| Strict cases (the mention names its gene, 73) | **56 (76.7%)** | 30 (41.1%) |
| `generic` mentions (65) | 63 (96.9%) | 0 |
| Gene-ID accuracy on cases expecting a gene | 86.2% | |
| Family recall | 100% (30/30) | |

**Scored view (denylist, [#114](https://github.com/Cellular-Semantics/atlas-skills/issues/114)).**
The curators' advice was to leave the disputed terms out of the gold standard, and
`gic_benchmark.py` now does so by default (`--include-denylisted` runs them). The
package's [denylist](../../packages/gene-identity-eval/README.md#the-denylist) removes
44 cases, 24 of them in `l4`. On the other 144 the frozen baseline is **144/144**
(strict macro-F1 0.7061), because all 19 failures and 5 passes are among the 24.
The 149/168 above is still the run as it was made, and the tests pin both views. On the
scored tier nothing is left to fail, so it checks that the skill still gets the rest right;
it does not measure family names, which are exactly what was removed.

Always answering `NO_SINGLE_GENE` scores 95/168 (56.5%), and 42 of the skill's
passes needed the `generic` allowance, so the strict row is the honest
headline. By stratum: easy 29/30, `lookup_wrong` 24/28, `lookup_ambiguous`
27/40, `lookup_no_match` 39/40, `family` 30/30. The 19 failures are 15 times the
skill answering `NO_SINGLE_GENE` where the gold names one member (Akt, NF-kB,
p38, PI3K, Erk, STAT5, TAP, eIF2B, ...), 2 wrong member of a pair (CD8 → CD8A,
Rab7 → RAB7A), 1 wrong gene (CXCL4 → Pf4) and `BMP1` left `UNRESOLVED`. [A case-by-case review](nlm-gene-l4-failures.md)
finds 13 of the 15 are the gold labelling a family by one member, 2 ambiguous, none a
clear skill error. The 19-case pilot of the same day
(15/19, [run](runs/2026-11-30-nlm-gene-l4-quote-title-c6c4d67.json)) is a
slice of this tier, not a baseline.

**Plugin smoke after the hook fix (2026-12-16, plugin 0.3.4).** All eight cases of
`plugins/gene-identity/evals/smoke/`, `--runs 1`: 8/8 at 1.00, $1.44, 63 s. The hook
now also checks records after Bash writes; no case's score changed.

**Stability of the failures (2026-12-16, plugin 0.3.4).** The 19 baseline failures,
re-run twice by id (`--case` takes comma-separated globs), $5.03 each, nothing voided
or errored: [run 1](runs/2026-12-16-nlm-gene-l4-quote-title-13e836f.json),
[run 2](runs/2026-12-16-nlm-gene-l4-quote-title-13e836f-2.json). Both scored 1/19, and
they agree on every case. The same 18 fail with the same outcome and gene each time;
the one that passes, `nlm-27248656-08` (p38 → Mapk14, one of the three p38 mentions the
gold names as MAPK14), had failed in the baseline. So the failures are not noise:
each is a stable answer, and the 13 family cases keep answering `NO_SINGLE_GENE`. This
is a sample of two re-runs of the failing slice only. It says nothing about the 149
that passed, so the baseline's 149/168 remains a single run of the whole tier.

**Per outcome.** Each case has a gold outcome and the skill's; a `GENE` counts
as a true positive only with an accepted ID, so a wrong ID is a false positive
and a false negative. *Lenient* scores as accuracy does: a `generic` mention
answered `NO_SINGLE_GENE` is correct. *Strict* holds the gold outcome as
annotated, so those 42 passes become `GENE` misses.

| Outcome | Lenient: support | P | R | F1 | Strict: support | P | R | F1 |
|---|---|---|---|---|---|---|---|---|
| `GENE` | 96 | 0.963 | 0.802 | **0.875** | 138 | 0.963 | 0.558 | 0.706 |
| `NO_SINGLE_GENE` | 72 | 0.828 | 1.000 | **0.906** | 30 | 0.345 | 1.000 | 0.513 |
| Macro-F1 | | | | **0.890** | | | | 0.610 |

The one `UNRESOLVED` (BMP1) is a false positive with no gold support, so it is
left out of the macro average. The shape is the failure list above: when the
skill names a gene it is right (precision 0.963, 3 wrong IDs of 80); its misses
are all over-refusal, the 15 named genes answered `NO_SINGLE_GENE`.
`test_gic_benchmark.py` freezes these counts.
