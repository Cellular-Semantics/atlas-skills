# dataset-retrieval evals (repo-only)

Two things here: the smoke cases' graders, tested offline, and the record check's
catch rate (does `dataset-retrieval check` flag a wrong record?).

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

There is no accuracy benchmark yet; the gold set is L4 (issue #59).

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
