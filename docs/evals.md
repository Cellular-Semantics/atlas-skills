# Evals in this repo

How every plugin here is evaluated, where each kind of eval lives, and what to
run when. Package unit tests (`packages/*/tests`) are covered by `dev.sh` and
CI and are not repeated here. This page is about checking **skill behaviour**
and **answer accuracy**, which need a real agent.

> **Status (2026-12).** The top-level `evals/` is now split per plugin, and
> author-annotation-columns' behaviour cases moved into `claude plugin eval`
> format inside the plugin ([#37](https://github.com/Cellular-Semantics/atlas-skills/issues/37)).
> onto-mapping's cases that need no code to grade now ship as `claude plugin
> eval` cases too ([#38](https://github.com/Cellular-Semantics/atlas-skills/issues/38)).
> remote-h5ad-obs has its first `smoke` case ([#40](https://github.com/Cellular-Semantics/atlas-skills/issues/40)),
> so every plugin with a skill now has one. See [Migration](#migration).

## Three layers

| Layer | Question | Who runs it | Cost | Lives in |
|---|---|---|---|---|
| **Smoke and behaviour** | Does the skill fire, use the right tools, and avoid the documented traps? Does it give a plausible answer on a handful of known datasets? | Anyone with the plugin: developers, reviewers, users | a few dollars | `plugins/<plugin>/evals/` |
| **Accuracy benchmark** | How often is the answer *correct*, against curated gold, across the whole test set? | Developers, before a release | slow; tens of dollars for a full run | `evals/<plugin>/` |
| **Gold data and metrics** | What counts as correct, and how it is scored | Imported by the benchmark | free | `packages/<name>-eval/` |

The reason for the split: `claude plugin eval` grades with regex, tool-use and
LLM graders but **cannot run code**. Anything scored by a metric (Jaccard,
precision and recall per tier, confidence intervals) needs a script, and so
stays in the repo.

## Layout

```
plugins/<plugin>/evals/            # ships with the plugin; `claude plugin eval` format
  <case>/prompt.md                 # what the agent is asked
  <case>/graders/*.md              # what a good answer looks like

evals/                             # repo-only developer tooling
  README.md                        # index: one row per plugin, what to run, cost
  <plugin>/                        # one directory per plugin with a benchmark
    README.md
    benchmark.py                   # or check.py: code-scored runs
    fixtures/                      # cached inputs, e.g. obs profiles, with PROVENANCE.json
  shared/                          # helpers used by more than one plugin

packages/<name>-eval/              # only when gold data has versions and provenance
  src/<name>/data/                 # snapshot + SOURCE.json, manifest, frozen baselines
  scripts/                         # dev-only: re-snapshot, rebuild manifest
```

## Rules

1. **`plugins/<plugin>/evals/` stays light.** It is installed with the plugin,
   so no large fixtures: a case points at a public dataset URL rather than
   bundling data. Aim for under ~10 cases and under ~$5 for `--tag smoke`.
2. **Every plugin with a skill has at least one `smoke` case.** Then one
   command per plugin checks that it works on someone else's machine:
   ```sh
   claude plugin eval <plugin> --tag smoke
   ```
3. **Tags.** `smoke` (the quick check), `behaviour` (tool choice, traps),
   plus free-form topic tags (`picker`, `tissue`, ...). Keep tags lowercase,
   in kebab-case.
4. **Every benchmark run is logged.** Each run writes one committed file to
   the plugin's run log (`evals/<plugin>/runs/`). The file records the command, the plugin version and commit, the
   exact models, the gold-set version, the metrics, the per-dataset results
   and the cost. An index is generated from the files. Files are never
   overwritten, so the log holds every run, not just the latest. A change in
   accuracy shows up as a diff in review.
5. **Gold data is pinned, never hand-edited.** A snapshot names the upstream
   commit and hashes every file. Fixes are applied on read, in code, with a
   review note. A frozen baseline is re-scored by a test, so a gold change that
   moves an old number fails the build.
6. **Test-set membership is fixed once results are published on it.** Adding
   datasets goes into a separate tier, or comes with a re-scored baseline in
   the same change.
7. **Nothing here runs in CI.** The agent-driven layers cost money and read
   real data. Their graders and scoring code are pure functions, and *those*
   are unit-tested in CI.

## What to run when

| You changed | Run |
|---|---|
| A SKILL.md or agent prompt | `claude plugin eval <plugin> --tag smoke` against a local-scope install |
| Picker or matching logic | the benchmark's default subset, then the full run before release |
| Gold data (new snapshot) | package tests: the frozen-baseline test says whether old numbers moved |
| A release tag | the plugin's full `evals/` suite against the published install |

## Per plugin

| Plugin | Smoke / behaviour | Accuracy benchmark | Gold |
|---|---|---|---|
| author-annotation-columns | 8 `smoke` cases in `plugins/author-annotation-columns/evals/smoke/` (generated by `evals/author-annotation-columns/smoke_cases.py`); 9 `behaviour` cases in `plugins/author-annotation-columns/evals/behaviour/` | `evals/author-annotation-columns/benchmark.py`: cell type, n73 + l4 tiers | `packages/obs-column-eval` |
| gene-identity | 8 `smoke` cases in `plugins/gene-identity/evals/smoke/` (`d1-quote-overrides-lookup`, `sp-region-not-a-gene`, `camkii-family`, `neun-antibody`, `crf-no-evidence`, `several-names-one-call`, `gene-table-offline`, `lookup-failed-reported`); graders unit-tested offline in `evals/gene-identity/` | `evals/gene-identity/gic_benchmark.py`: 13 gic cases, three variants; `--set nlm-gene --tier l4`, 168 NLM-Gene cases by lookup stratum | gic: in-repo JSON from evidencell, pinned by commit; NLM-Gene: `packages/gene-identity-eval` (Zenodo 5089049, CC0) |
| dataset-retrieval | 4 `smoke` cases in `plugins/dataset-retrieval/evals/smoke/` (`geo-picks-counts`, `normalised-only-reported`, `scp-login-wall`, `taxonomy-id-not-a-dataset`); graders unit-tested offline in `evals/dataset-retrieval/` | `evals/dataset-retrieval/retrieval_catch_rate.py`: the record check's catch rate against mutated records (L3); `evals/dataset-retrieval/dr_benchmark.py`: 14 gold deposits, `--tier l4|loadable|guarded`, scored on file choice, counts vs normalised, blocker honesty, false substitution and status (L4; the naive floor is logged, the agent baseline is pending) | `packages/dataset-retrieval-eval`: gold judged from the skill's rules and a read of each deposit, against `list-files` output pinned on 2026-12-07 |
| onto-mapping | 4 `smoke` cases in `plugins/onto-mapping/evals/smoke/` (`one-annotation-short-path`, `cortex-with-region`, `short-path-must-not-fire-on-an-ambiguous-string`, `stage-weeks`) and 6 `behaviour` cases, generated from `cases-core.json` by `evals/onto-mapping/plugin_cases.py` | `evals/onto-mapping/check.py`, its own harness: all the cases, including those a regex cannot grade; `evals/onto-mapping/om_benchmark.py`: 42 real fetal tissue records, scored on the term (L4) | in-repo JSON cases; `evals/onto-mapping/gold/uberon-hdca.json`: the curator-agreed answers from `docs/hdca-fetal-tissue/` |
| paper-access | 6 `smoke` cases in `plugins/paper-access/evals/smoke/` (`captions-from-jats`, `no-supplements-reported-as-none`, `size-guard-asks`, `rough-citation-resolves`, `unreachable-reported-as-unreachable`, `unresolvable-no-invented-id`) | `evals/paper-access/pa_benchmark.py`: `--set resolution` (rough citations, gold PMID/DOI or none) and `--set availability` (jats, free PDF, closed), tier `l4`; plus the two catch rates | `packages/paper-access-eval`: Europe PMC reference linkage and Unpaywall status, snapshot-dated |
| remote-h5ad-obs | 1 `smoke` case in `plugins/remote-h5ad-obs/evals/smoke/` (`reads-obs-without-download`); graders unit-tested offline in `evals/remote-h5ad-obs/` | none | none |
| atlas-tools | none (empty plugin; bundles three plugins) | none | none |

## Migration

[#27](https://github.com/Cellular-Semantics/atlas-skills/issues/27) moved the
existing suites into this layout, and
[#37](https://github.com/Cellular-Semantics/atlas-skills/issues/37) finished it
for author-annotation-columns, and [#38](https://github.com/Cellular-Semantics/atlas-skills/issues/38)
for onto-mapping, and [#40](https://github.com/Cellular-Semantics/atlas-skills/issues/40)
added remote-h5ad-obs's `smoke` case. Nothing is left to move.
