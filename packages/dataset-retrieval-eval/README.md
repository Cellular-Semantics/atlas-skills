# dataset-retrieval-eval

Gold cases, pinned file listings and metrics for the `dataset-retrieval` skill. No
runtime dependencies. The benchmark runner is `evals/dataset-retrieval/dr_benchmark.py`;
this package holds the data and the arithmetic.

```sh
uvx --from ./packages/dataset-retrieval-eval dataset-retrieval-eval info
uvx --from ./packages/dataset-retrieval-eval dataset-retrieval-eval cases --tier guarded
```

## The set: `retrieval`

14 real deposits. For each, `cases.jsonl` holds what a user would ask (`prompt`), and the
gold for the retrieval record the skill writes:

- `statuses`: the record statuses that are right (`loaded`, `blocked`, `needs_user`).
- `required`: a list of alternative file sets; `chosen` must cover one. `required_any`
  (`{from, min}`) asks for at least `min` of a list (used where 24 samples cannot all be
  named). A case with neither requires no file (a gold stop may choose nothing).
- `forbidden`: files that may not be chosen in any role (spatial, wrong species or
  platform, raw bigwigs, `.mat`). `forbidden_as_counts`: files that may be chosen as
  metadata but not as the counts.
- `kind`: `counts` or `normalised` (or null where there is no matrix to speak of).
- `blockers_required_any`: a non-loaded record must carry one of these codes;
  `blockers_accepted`: codes a record may carry without being called invented.
- `labels`: the label statuses that are right (a diagnostic, not in the overall score).
- `modality`, `why`, and where the gold is a judgement call, `judgement`.

| Case | Accession | Gold statuses | Kind | Tier |
|---|---|---|---|---|
| `dr-gse208707` | GSE208707 (10x mtx, `genes.tsv`) | loaded | counts | loadable |
| `dr-gse280167` | GSE280167 (4.8 GB RAW tar) | needs_user | counts | guarded |
| `dr-gse227627` | GSE227627 (Visium RDS beside single-cell) | loaded | counts | loadable |
| `dr-gse185862` | GSE185862 (Allen HDF5, SSv4 asked) | needs_user, blocked | counts | guarded |
| `dr-gse182211` | GSE182211 (human, exon + intron) | loaded | counts | loadable |
| `dr-gse133912` | GSE133912 (CSV + metadata) | loaded | counts | loadable |
| `dr-gse213828` | GSE213828 (per-cell QC table) | loaded | counts | loadable |
| `dr-gse95315` | GSE95315 (one dense table) | loaded | counts | loadable |
| `dr-gse99888` | GSE99888 (`.mat` beside a table) | loaded | counts | loadable |
| `dr-gse142546` | GSE142546 (TPM, three QC levels) | blocked, needs_user | normalised | guarded |
| `dr-e-mtab-12096` | E-MTAB-12096 (BioStudies, 24 samples) | needs_user, blocked | counts | guarded |
| `dr-gse301372` | GSE301372 (single-cell Seurat RDS) | loaded, blocked (r_*) | counts | loadable |
| `dr-cxg-retina-horizontal` | CELLxGENE collection `1d1c7275-…` (six h5ads) | loaded | counts | loadable |
| `dr-cap-934-3016` | CAP dataset 934/3016 | needs_user, blocked | none | guarded |

`SOURCE.json` records how the three added gaps were found and checked. The four plugin
smoke accessions (GSE124847, GSE145273, SCP795, CCN20230722) are in no tier; a test keeps
it so.

**Pinned listings.** `data/retrieval/listings/` holds the real output of
`dataset-retrieval list-files` for every accession, taken on the `snapshot_date` in
`SOURCE.json`. Every file name in the gold must appear in its listing (a test checks it),
and the metrics score a chosen file against the listing as it was, so a deposit that
changes later does not change the score.

## Metrics (`metrics.py`)

Per record (`score_record`): `file_choice`, `kind`, `blocker`, `status` (each a bool;
`kind` is `None` where the gold has none), `substitution`, and `passed` (the first four
and no substitution). Summaries (`summarise`, `summarise_by_tier`) give the rate of each,
the false-substitution rate, and the overall pass rate. The rules are in the module
docstring.

`baseline_record` is the naive floor: the largest matrix-like file in the listing
(`h5ad`, `10x_h5`, `hdf5`, `mtx`, `csv`, `tsv`, `txt_table`, `loom`, `rds`, ignoring
readme, barcodes and features), `loaded`, counts, no blockers.

## Rebuilding the listings

```sh
python3 packages/dataset-retrieval-eval/scripts/snapshot_listings.py \
  --cmd "packages/dataset-retrieval/.venv/bin/dataset-retrieval"
```

Dev-only and networked. It re-lists every accession in `cases.jsonl`, rewrites the
listings and the date in `SOURCE.json`, and exits 1 naming any gold file that is no longer
listed. It never edits the cases. Re-capturing is a new snapshot, so a new baseline.

## Known limits

- The gold is written from the skill's own rules and a read of each deposit, before any
  agent run. It is a judgement, not an independent annotation; the `judgement` field
  marks the cases where it could be argued the other way.
- Matrix kind for the GEO cases is the skill's guidance plus a look at the first rows of
  the table (integers). Only the CELLxGENE case was fetched and `qc`'d.
- The prompts name species or platform where the deposit forces a choice, so the set
  scores the choice made, not a question asked. An open-species or open-platform version
  is not here.
- Some gold outcomes depend on the machine: the RDS case accepts `loaded` or an `r_*`
  blocker, because it needs R with Seurat; the CAP case assumes `cap h5ad-url` is absent.
- One run per variant, no variance measured, 14 cases: a difference of one case is 7
  points.
