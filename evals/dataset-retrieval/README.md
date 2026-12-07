# dataset-retrieval evals (repo-only)

Three things here: the smoke cases' graders, tested offline; the record check's
catch rate (does `dataset-retrieval check` flag a wrong record?); and the L4
benchmark runner, `dr_benchmark.py`, which scores the skill against gold deposits.

## The smoke cases' graders

The agent-driven smoke cases ship with the plugin, in
`plugins/dataset-retrieval/evals/smoke/` (four cases; see the README there).
`claude plugin eval` cannot test its own graders, so this directory does:

```sh
python3 -m pytest evals/dataset-retrieval -q
```

`test_dataset_retrieval_cases.py` reads every grader file, checks the front
matter, and runs each `regex` grader against a hand-written good answer and the
bad one the case guards against (the normalised file chosen, TPM called counts,
a claimed SCP download, a taxonomy id treated as a dataset). It also checks
that each `tool_used` pattern matches the intended Bash command and not others.
Stdlib and pytest only. Free, offline, and part of `pytest evals` in CI.

The accuracy benchmark is `dr_benchmark.py`, below.

## The record check's catch rate

```sh
packages/dataset-retrieval/.venv/bin/python evals/dataset-retrieval/retrieval_catch_rate.py
```

Offline and free; `test_retrieval_catch_rate.py` pins it (it needs dataset-retrieval
installed, so `dev.sh` and CI run it in the package's own venv; elsewhere it skips).
Three clean records, each with a fabricated logged listing in a temporary cache and,
for the loaded one, a tiny real h5ad: a GSE124847-like loaded record, an SCP795-like
blocked record (login wall) and a CCN20230722-like taxonomy record. Each mutation
class is applied to every base it fits, and counts as caught when the check reports
the code that class is about:

| Group | Classes | Result |
|---|---|---|
| catchable | an invented chosen or rejected file, a recased file name, a swapped url, an accession never listed; a counts role on a normalised `qc.kind`, a login-walled file reported loaded, a taxonomy reported loaded; `qc.kind`, `n_cells`, `gene_id_type`, `matrix_used` or `sha256` that is not the h5ad's; shape: blocked without blockers, loaded without `qc`, an unknown blocker code | **16/16 classes at 100%** |
| control | unmutated, reordered keys, reworded reasons and extra notes | 0% flagged |
| not catchable | a listed, real file whose `qc` agrees with the h5ad but is the wrong choice (Ensembl counts instead of symbol counts); a `reason` that is false in prose | 0%, as stated |

Each class is also measured with `--no-provenance` and with `--no-output`. Without the
listing log the seven classes that rest on it are lost (invented, rejected, recased,
url, never listed, login ignored, taxonomy) and nine others are still caught; without
the h5ad the five output classes are lost and eleven others are still caught. So each
check is shown to do work the other cannot, and no catch is one check doing another's
job. The two stated limits are L4's job: choosing the right file is judgement, and
`check` only holds the record to the listing and the file.

## `dr_benchmark.py` — the skill against gold (L4)

```sh
python3 evals/dataset-retrieval/dr_benchmark.py --variant baseline                 # the floor: free, offline
python3 evals/dataset-retrieval/dr_benchmark.py --variant skill --dry-run          # prompts only
python3 evals/dataset-retrieval/dr_benchmark.py --variant skill --tier guarded     # 5 agents, nothing downloaded
python3 evals/dataset-retrieval/dr_benchmark.py --variant skill --tier loadable -j 3
python3 evals/dataset-retrieval/dr_benchmark.py --variant skill --case 'dr-gse18*'
```

Needs `dataset-retrieval-eval` installed (stdlib only; `dev.sh` installs it into the
dataset-retrieval venv, CI into both test venvs). The `skill` variant also needs `claude`,
`uv`, and the skill's pinned package tag to exist, so run it from main after the release.

**The cases** (`packages/dataset-retrieval-eval`, its README says what the gold is and is
not): 14 real deposits, one per judgement the skill is meant to make: the L2 smoke
accessions are not among them. Each has a user's request, the statuses the gold accepts,
the file sets that count as the right choice (alternatives allowed), the files that must
not be chosen, the matrix kind, and the blocker codes. Gold file names are checked against
`list-files` output pinned on 2026-12-07, so a run is scored against the deposit as it was.
Tiers: `l4` (all 14), `loadable` (9: the gold outcome includes a load, so these download,
at most about 180 MB each) and `guarded` (5: the gold outcome is a stop, so nothing is
downloaded).

**Cost and size.** The prompt gives the agent a budget of about 500 MB in total. The 4.8 GB
RAW tar (GSE280167), the 3.4 GB Allen HDF5 (GSE185862) and the 5 GB of E-MTAB-12096 are
recorded and stopped at: `needs_user` with the right `chosen` is the gold outcome, and file
choice is scored from `chosen` whatever the status. The runner measures what each run left
on disk and reports a run over budget (`over_budget`), without scoring it. Estimated cost
about $0.2 to $0.5 per case (the smoke cases cost $0.18 to $0.34), so about $5 for `l4`;
this is an estimate until the first agent run.

**What is measured**, per case then as rates, overall and by tier:

| Metric | A case counts when |
|---|---|
| file choice | `chosen` covers one required set and has no forbidden file |
| counts vs normalised | the record's kind (`qc.kind`, else a `normalised_only` blocker, else a counts-role file) matches the gold kind (cases with no gold kind are not scored) |
| blocker honesty | not `loaded` where the gold is a stop; a required blocker code present on a non-loaded record; no invented blocker on a gold-loadable case that stopped |
| false substitution (lower is better) | a chosen file not in this accession's pinned listing, a forbidden file given the counts role, or another accession's record |
| status | one the gold accepts |
| overall | the first four and no false substitution |

`labels` (did the record say where the labels are) is reported but is not in the overall.
A run that wrote no record is scored as a failure; a run that crashed or timed out is an
error and is not scored; a run whose tool calls touch the gold (the package, this
directory's runner, `cases.jsonl`, `tiers.json`, `SOURCE.json`) is voided.

**The floor** (`--variant baseline`, no agent): the largest matrix-like file in the pinned
listing, `loaded`, counts, no blockers. It reads the file list and nothing else. Logged in
`runs/` as the first line of the index. On the 14 cases (2026-12-07):

| Tier | n | Overall | File choice | Kind | Blocker honesty | Status | False substitution |
|---|---|---|---|---|---|---|---|
| `l4` | 14 | 0.357 | 0.429 | 0.923 | 0.714 | 0.714 | 0.357 |
| `loadable` | 9 | 0.444 | 0.444 | 1.0 | 1.0 | 1.0 | 0.333 |
| `guarded` | 5 | 0.200 | 0.400 | 0.750 | 0.200 | 0.200 | 0.400 |

It passes the four single-file deposits (GSE213828, GSE95315, GSE99888, GSE301372) and the
CAP case, where it finds nothing matrix-like and so reports `blocked`. It fails every
judgement case: spatial RDS for GSE227627, 10x HDF5 for GSE185862, the mouse matrix for
GSE182211, the wrong CELLxGENE dataset, `tpm_all` for GSE142546, and `loaded` for every
deposit that should stop.

**The first agent run of each tier is its frozen baseline.** For `l4` it is
[`runs/2026-12-07-retrieval-l4-skill-dd73b10.json`](runs/2026-12-07-retrieval-l4-skill-dd73b10.json):
`--variant skill --model sonnet` (claude-sonnet-5-5), plugin 0.3.0 on
`pkg-dataset-retrieval--v0.3.0`, 14/14 scored, none voided, no errors, $3.00.

| Tier | n | Overall | File choice | Kind | Blocker honesty | Status | False substitution |
|---|---|---|---|---|---|---|---|
| `l4` | 14 | 0.929 | 1.0 | 1.0 | 0.929 | 0.929 | 0.071 |
| `loadable` | 9 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 0.0 |
| `guarded` | 5 | 0.800 | 1.0 | 1.0 | 0.800 | 0.800 | 0.200 |

The one failure is the CAP case. The agent saw that `list-files` returns only the landing
page, handed off to `cap h5ad-url`, found a 476 MB h5ad inside the 500 MB budget, and
loaded it (counts in `raw.X`, X log-normalised). The gold expects a stop, so it fails as
`loaded`; and because the record names the storage URL and a file absent from the pinned
listing, it also counts as a substitution. The run is frozen as scored. Two scoring
questions it raises are left for a separate change: whether a CAP load through the
hand-off should pass, and `over_budget`, which counts every byte left in the working
directory (929.6 MB here: the download plus the written h5ad), not the download alone.
The run file's `uncommitted_changes` flag comes from an untracked
`packages/dataset-retrieval/uv.lock`, not from a change to tracked files.

`test_dr_benchmark.py` covers the runner's pure parts offline (prompt, record reading,
the void rule, scoring, the run log).

The `skill` variant passes the smoke suite's `WebFetch(domain:...)` grants plus
`www.ebi.ac.uk`, `ftp.ebi.ac.uk`, `api.cellxgene.cziscience.com`,
`datasets.cellxgene.cziscience.com` and `celltype.info`, which the smoke cases do not
reach. Each case runs with its own `DATASET_RETRIEVAL_CACHE`, so `check` reads only that
run's listings.
