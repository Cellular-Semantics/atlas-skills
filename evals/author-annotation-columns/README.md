# author-annotation-columns: repo-side evals

The second test layer the repo rules ask for. `packages/*/tests/` check
deterministic logic; this directory holds the **accuracy benchmark** — is the
picker *correct*, scored against curated gold. **Skill behaviour** — does the
right skill fire, does the agent reach for the right flag, does it read the
result correctly and avoid the documented traps — moved into the plugin itself
in [#37](https://github.com/Cellular-Semantics/atlas-skills/issues/37); see
below.

## Plugin smoke and behaviour cases

Both ship with the plugin as `claude plugin eval` cases:
[`plugins/author-annotation-columns/evals/`](../plugins/author-annotation-columns/evals/README.md).

- **`smoke/`** is generated from the gold set by `smoke_cases.py`; regenerate
  it after a gold or subset change, and `test_smoke_cases.py` fails until you
  do.
- **`behaviour/`** is nine hand-written cases, one documented trap each:
  `read-obs-once` (obs pulled once, profiled locally), `numeric-clusters-rejected`
  (`leiden`/`louvain` are cluster indices, not labels), `constant-columns` (every
  candidate constant has no author column), `annotation-hierarchy` (all three
  levels of `celltype.l1/l2/l3`), `label-beside-cluster-index` (rejecting
  `seurat_clusters` must not cost `author_cell_type`),
  `standardised-request-does-not-trigger` (a request for the portal's
  `cell_type` must not spend a picker), `age-at-event-not-collection`,
  `continuous-age-and-date-of-birth` and `exposure-is-not-disease` (the
  sample-field picker's traps: age-shaped decoys, a continuous age that is
  still a pick, and exposures that are not diagnoses). Each is one of the
  datasets in the benchmark subset, so a failure here and a failure there point
  at the same file. `test_behaviour_cases.py` in this directory asserts, free
  and offline, that every grader passes the answer it should and fails the one
  it should not.

```sh
claude plugin eval author-annotation-columns --tag smoke     # ~$4
claude plugin eval author-annotation-columns --tag behaviour # ~$5
```

Flags for both (allowed tools, the sandbox's network domains, cost) are in the
plugin's [`evals/README.md`](../plugins/author-annotation-columns/evals/README.md).

## `benchmark.py` — is the picker correct

```sh
python3 evals/author-annotation-columns/benchmark.py                 # the eight default datasets
python3 evals/author-annotation-columns/benchmark.py --all           # all 187 (n73 + l4); slow, not free
python3 evals/author-annotation-columns/benchmark.py --tier l4       # one tier (~$24 for l4)
python3 evals/author-annotation-columns/benchmark.py --tier l4 --freeze  # ... and make it l4's baseline
python3 evals/author-annotation-columns/benchmark.py --profiles-only # refresh the profile cache, no agent
```

**Cell type only.** Scored against the CL_KG gold set in
`packages/obs-column-eval`. **The report is per tier**: n73 and l4 each get
their own metrics and their own delta against that tier's frozen baseline, on
the same datasets, so a change is visible as a delta rather than an absolute.
A run covering both tiers adds an `all` figure that counts each CELLxGENE
dataset once (n73 holds four twice; their scores are averaged), the n73 - l4
gap (how much the picker leans on the datasets it was developed against), and
l4 by curation sheet. See [`docs/benchmark.md`](../docs/benchmark.md).

There is no equivalent arm for tissue, stage and disease yet — the gold set is
one dataset. `obs-column-eval candidates evals/author-annotation-columns/fixtures/profiles` narrows what
to curate next; [`docs/sample-fields.md`](../docs/sample-fields.md) says what
would have to happen to turn it into a number.

Two stages. Profiles are committed and deterministic, so a rerun costs no
bandwidth. Picks are cached under `evals/author-annotation-columns/.cache/picks/`, so a spend ceiling or a
Ctrl-C costs only the datasets still outstanding. A cached pick is reused only
if the same picker made it: the same plugin version and the same
`author-celltype-picker` definition. Anything else is picked again, and
`--force-picks` ignores the cache entirely.

### The run log

Every `--all` or `--tier` run is logged: one committed JSON file per run in
[`runs/`](runs/), with a generated index, [`runs/README.md`](runs/README.md).
`--log` logs a smaller run too, `--no-log` skips one, and `--note "..."` says
why the run was made. A run file records:
- the command;
- the plugin version, commit and agent hash, and the **exact models used**
  (the agent declares an alias, `model: sonnet`, which moves over time);
- the gold snapshot and profile reader;
- per-tier metrics with the delta against each tier's frozen baseline;
- per-dataset picks, misses and extras;
- the cost.

The full transcripts stay in the gitignored `results/` directory. A run file is
never edited after it is written, apart from its `note`; after a hand edit,
regenerate the index with `python3 evals/author-annotation-columns/run_log.py`. A run file goes in the PR
that it measures, so a change to the picker shows up as a diff in review rather
than as a claim.

### This arm needs no tag

Unlike the plugin's `smoke` and `behaviour` suites, the accuracy arm can run against the working tree. The
picker sub-agent is declared `tools: Read` — it reads a profile file and returns
JSON, and never shells out — so it never touches the pinned `uvx` command.
And it inherits the cwd rather than isolating to a temp directory, so a
**local-scope** install is visible to it:

```sh
claude plugin marketplace add "$PWD" --scope local
claude plugin install author-annotation-columns@atlas-skills --scope local
python3 evals/author-annotation-columns/benchmark.py --all --note "why this run"
```

Its two CLIs, `h5ad-obs` and `obs-column-eval`, run from the working tree
(`uv run --with-editable packages/<pkg>`), not from a released pin. The run log
records the gold snapshot and `--freeze` writes baselines from the working tree,
so the scorer must be the working tree too; a pin that fell behind would score
against older gold while the log named the newer. `H5AD_OBS_CMD` and
`OBS_COLUMN_EVAL_CMD` still override them, e.g. with a venv `dev.sh` built.

Local scope writes to `.claude/settings.local.json`, which is gitignored, and
does not disturb whatever is installed at user scope. Remove it afterwards with
`claude plugin uninstall author-annotation-columns@atlas-skills --scope local`.

So the accuracy number can be measured, reviewed and landed *before* a release
is tagged; only the plugin's `smoke` and `behaviour` suites have to wait for one.

## Layout

```
benchmark.py                        profile -> pick -> score, for the accuracy arm
run_log.py                          builds and writes a run record, regenerates runs/README.md
smoke_cases.py                      generates plugins/author-annotation-columns/evals/smoke/ from the gold set
picks_catch_rate.py                 the picks hook's catch rate against mutated picks
graders.py                          classify_error (infra vs. regression) for benchmark.py,
                                     plus KINDS/grade_one/grade/score -- shared with
                                     cap_skills, kept for portability, unused in this repo
                                     now that checks.json is gone (#37)
test_cases.py                       unit tests for the gold-set provenance, pick recovery
                                     and the picks cache (free, offline)
test_graders.py, test_smoke_cases.py, test_picks_catch_rate.py, test_run_log.py
                                     unit tests for the files above
fixtures/profiles/                  committed obs profiles, one per gold dataset
runs/                                one committed JSON file per accuracy-benchmark run
```

The behaviour cases that used to live in `cases/`, scored by `runner.py` and
`checks.json`, moved into the plugin in
[#37](https://github.com/Cellular-Semantics/atlas-skills/issues/37):
[`plugins/author-annotation-columns/evals/behaviour/`](../plugins/author-annotation-columns/evals/README.md),
in `prompt.md` + `graders/*.md` format, with `test_behaviour_cases.py` here
exercising their `regex` and `tool_used` graders offline. `claude plugin eval`
additionally brings a no-plugin **ablation arm**, which `runner.py` lacked and
which matters: without it, a case a bare model could answer from latent
knowledge scores the same as one the skill actually earned.

## Writing a rejection check without punishing a better answer

Most behaviour cases pin a column the picker must **not** choose. The naive
check — a bare `match: not_contains` on the column name — fails the best
possible answer, the one that says "I rejected `leiden` because its values are
integers". So the negative graders match the column name only near picking
language (`picks?`, `pick(?:ed|ing)?`, `select(?:ed)?`, ...), and
`test_behaviour_cases.py` asserts both directions for every one of them: the
answer that should pass does, and the answer that should fail does.

Run those free, before spending anything:

```sh
python3 -m pytest evals -q
```

This is not hypothetical. On the suite's first real run (under `runner.py`,
before #37), `read-obs-once` failed — not because the skill was wrong but
because the skill was *right*: it listed `cell_type_ontology_term_id` among
the columns it had rejected and why, which SKILL.md explicitly asks it to do,
and a bare negative check on the column name marked that wrong. It was the one
rejection check with no both-directions test. Every one has one now.

## First run

Run for the first time on **2026-09-29**, against atlas-tools 0.2.0 (the bundle these skills shipped in before they were split into per-skill plugins): **5 of 6 cases
clean, $2.02**. The sixth failed on a bad check of mine, not on the skill — see the
section above. Re-running the whole suite costs about $2 and takes ten minutes.

## Brittleness

The cases assert the **content of live third-party datasets**. A CELLxGENE
re-ingest or a revised annotation can move them. Expectations were measured on
**2026-09-28** and each case's `graders/criteria.md`, in the plugin now, records
what was there then; when one fails, check whether the dataset changed before
assuming the skill did.

The CDN URL is keyed on `dataset_id` and is stable across revisions, but the
obs columns behind it are not.

## Infrastructure versus regression

A run stopped by a spend or rate limit is reported separately and not counted as
a failure in the accuracy benchmark — `graders.classify_error` and
`graders.INFRA_MARKERS` list what that looks like. Scoring those as failures
buries a real regression under noise. Rerun them. `claude plugin eval` reports
the `smoke` and `behaviour` suites' own infrastructure stops separately in the
same way.
