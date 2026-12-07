# Evals

Repo-only eval tooling, one directory per plugin. The rules, the three layers
and the target layout are in [`docs/evals.md`](../docs/evals.md). This page
lists what each plugin has and what to run.

Smoke and behaviour cases in `claude plugin eval` format ship with each plugin,
under `plugins/<plugin>/evals/`. Code-scored benchmarks and their fixtures live
here, because `claude plugin eval` cannot run code.

| Plugin | Here (repo-only) | Shipped with the plugin | Run | Cost |
|---|---|---|---|---|
| author-annotation-columns | [`author-annotation-columns/`](author-annotation-columns/README.md): the accuracy benchmark (`benchmark.py`), the run log | 8 `smoke` cases and 9 `behaviour` cases in `plugins/author-annotation-columns/evals/` | `python3 evals/author-annotation-columns/benchmark.py`; `claude plugin eval author-annotation-columns --tag smoke`; `claude plugin eval author-annotation-columns --tag behaviour` (flags in the plugin's `evals/README.md`) | ~$5 per behaviour suite; ~$4 per smoke run; tens of dollars for a full benchmark |
| gene-identity | [`gene-identity/`](gene-identity/README.md): the gic benchmark, 13 cases from evidencell (`gic_benchmark.py`), the run log; the record check's catch rate (`record_catch_rate.py`); the NLM-Gene tier (`--set nlm-gene --tier l4`, cases from `packages/gene-identity-eval`) | 4 `smoke` cases in `plugins/gene-identity/evals/smoke/` | `python3 evals/gene-identity/gic_benchmark.py`; `claude plugin eval gene-identity --tag smoke` (flags in the plugin's `evals/README.md`) | baseline free; ~$4 for both gic agent variants; ~$20 for the NLM-Gene l4 tier; $0.72 per smoke run |
| dataset-retrieval | [`dataset-retrieval/`](dataset-retrieval/README.md): the offline test of the smoke cases' graders (`test_dataset_retrieval_cases.py`); the record check's catch rate (`retrieval_catch_rate.py`); the L4 benchmark (`dr_benchmark.py`: `--tier l4|loadable|guarded`, 14 cases from `packages/dataset-retrieval-eval`, floor logged, agent baseline pending) and its run log | 4 `smoke` cases in `plugins/dataset-retrieval/evals/smoke/` | `claude plugin eval plugins/dataset-retrieval --tag smoke --ablation none --allow-tools Write Bash -j 2` (flags in the plugin's `evals/README.md`); `python3 -m pytest evals/dataset-retrieval -q` (the catch rate needs the dataset-retrieval venv); `python3 evals/dataset-retrieval/dr_benchmark.py --variant baseline` (free) or `--variant skill` | tests, catch rate and the floor free and offline; smoke run 2026-12-07 (see the plugin's `evals/README.md`); benchmark agent run estimated at about $5 for `l4` (not yet run) |
| onto-mapping | [`onto-mapping/`](onto-mapping/README.md): JSON cases scored by `check.py` | none yet | `python evals/onto-mapping/check.py <run-file.json>` | one agent run per batch |
| paper-access | [`paper-access/`](paper-access/README.md): the manifest catch rate (`manifest_catch_rate.py`) and the citation catch rate (`refs_catch_rate.py`); the L4 benchmark (`pa_benchmark.py`: `--set resolution|availability --tier l4`, cases from `packages/paper-access-eval`) and its run log | 6 `smoke` cases in `plugins/paper-access/evals/smoke/` | `python3 evals/paper-access/manifest_catch_rate.py` and `refs_catch_rate.py` (need the paper-access venv); `claude plugin eval paper-access --tag smoke` (flags in the plugin's `evals/README.md`) | catch rate free and offline; smoke 6 cases, 2026-12-02 (see the plugin's `evals/README.md`) |
| remote-h5ad-obs | none yet | none yet | | |
| spatial-cell-positions | [`cell-positions/`](cell-positions/README.md): the validator and QC catch rate on the real conversions (`catch_rate.py`); co-location runs per dataset (`run_colocation.py`, `region_report.py`); the evidence check's catch rate (`evidence_catch_rate.py`); the R reference comparison (`r_reference.py`) | 4 `smoke` cases in `plugins/spatial-cell-positions/evals/smoke/` | `packages/cell-positions/.venv/bin/python evals/cell-positions/<script>.py`; `claude plugin eval spatial-cell-positions --tag smoke` (flags in the plugin's `evals/README.md`) | scripts free and offline but need the converted data (and R for `r_reference.py`); smoke not yet run |
| atlas-tools | none (it has no skill of its own) | none | | |

Only the free, offline parts run in `dev.sh` and CI: `pytest evals` covers the
graders, the scoring code and the case files. It never drives an agent.
