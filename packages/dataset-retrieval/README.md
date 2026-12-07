# dataset-retrieval

Take a single-cell dataset given as an accession, a URL or a local file and get it to a
loaded, quality-checked AnnData `.h5ad`. Everything here is deterministic: the tool
reports what it finds (files, sizes, matrix kind, gene ids, what blocks it) and never
decides which file or which label column is the right one. That judgement belongs to the
skill or person calling it.

Every subcommand prints JSON to stdout with stable snake_case fields, declared in JSON
Schemas (see `schema`). A blocker is JSON
with a `blocker` field and a non-zero exit code.

```bash
uvx --from "dataset-retrieval @ https://github.com/Cellular-Semantics/atlas-skills/archive/refs/tags/pkg-dataset-retrieval--v0.3.0.tar.gz#subdirectory=packages/dataset-retrieval" dataset-retrieval --help
```

Or from a checkout: `pip install -e "packages/dataset-retrieval[test]"`.

Dependencies are anndata, numpy, scipy, pandas, h5py, httpx, psutil and jsonschema. There is no
scanpy: the mtx, 10x h5, loom and dense-table readers are written against scipy, h5py and
pandas. RDS conversion needs R with Seurat and SeuratDisk on the machine (see `load`).

## Subcommands

### `preflight PATH [--workdir DIR]`

Will it fit? Reads the shape from the file's metadata without loading the matrix (h5ad
`X` or `raw/X` attributes, 10x `.h5` shape, line counts of an mtx bundle's barcodes and
genes/features), estimates sparse-CSR memory as `cells * genes * 0.10 * 12 * 1.5` bytes,
and compares it with available RAM and with free disk in `--workdir` (default: the
current directory). Formats with no cheap dimensions (rds, loom, tables) fall back to a
file-size multiple (rds/robj x10, loom x3, else x5). It reports; it never prompts or
exits non-zero for "too big".

```bash
dataset-retrieval preflight atlas.h5ad --workdir /scratch
```

Fields: `path`, `method` (`h5ad_shape`, `10x_h5_shape`, `mtx_line_count`,
`file_size_heuristic`), `n_cells`, `n_genes` (null when unknown), `est_memory_gb`,
`available_memory_gb`, `fits_memory`, `free_disk_gb`, `file_size_gb`, `notes`.

### `list-files ACCESSION_OR_URL`

Recognises the identifier and lists the files behind it, with no downloading.

| Identifier | Portal | What is listed |
| --- | --- | --- |
| `GSE124847` or a GEO URL | `geo` | the HTTPS `suppl/` index (name, exact size via HEAD); a `*_RAW.tar` also gets its members from `filelist.txt`, marked with `archive` |
| CELLxGENE collection or dataset id, or a Discover URL | `cellxgene` | h5ad/rds assets from the curation API, with `dataset_title`, `cell_count`, `organism` |
| `E-MTAB-12096` | `biostudies` | the study's files with HTTPS URLs |
| `SCP795` | `scp` | study files from the public API; each carries `blocker: "login_required"` |
| `abc:expression_matrices/WMB-10Xv3/20230630/`, `s3://allen-brain-cell-atlas/...` | `abc` | the S3 listing (`files`, plus sub-prefixes in `directories`) |
| `CCN20230722` | `abc` | `kind: "taxonomy_reference"`, no files: a reference taxonomy, not a dataset |
| `nemo:...`, `dat-...`, BIL ids or URLs | `nemo`, `bil` | landing URL and a `manual` blocker |
| any other http(s) URL | `url` | one entry, size from HEAD |

```bash
dataset-retrieval list-files GSE280167
```

Output: `accession`, `portal`, `kind` (`dataset`, `taxonomy_reference`), `landing_url`,
`files`, `directories`, `blockers` (objects with `code` and `message`), `notes`. Each file
has `name`, `url`, `size_bytes` (or null), `format` (`h5ad`, `10x_h5`, `mtx`, `barcodes`,
`features`, `loom`, `rds`, `csv`, `tsv`, `txt_table`, `tar`, `mat`, `hdf5`, `xlsx`,
`other`) and `role_hint` (`counts`, `normalised`, `metadata`, `spatial`, `raw_reads`,
`readme`, `archive`, or null). The role is a guess from the file name. A CELLxGENE h5ad
holds counts in `raw.X` and normalised values in `X`: run `qc` to see.

### `fetch URL --out DIR [--yes] [--max-bytes N]`

Streamed download with sha256. A HEAD request comes first; if the size is unknown or over
`--max-bytes` (default 2 GiB) and `--yes` is absent it refuses with
`{"blocker": "confirm_size", "size_bytes": ...}` and exit 3. A file already present with
the matching size is not downloaded again (`cached: true`).

```bash
dataset-retrieval fetch https://ftp.ncbi.nlm.nih.gov/geo/series/GSE124nnn/GSE124847/suppl/GSE124847_OLM_gene_counts.tsv.gz --out data/
```

Fields: `url`, `path`, `size_bytes`, `sha256`, `cached`.

### `load PATH [PATH...] --out OUT.h5ad [options]`

Reads the inputs into one AnnData and always writes an h5ad.

- `--format auto|h5ad|mtx|10x_h5|loom|csv|tsv|rds` (default `auto`, from the extension and
  a peek inside HDF5 files).
- **mtx**: a directory, or the matrix/barcodes/features files. `genes.tsv` (1 or 2
  columns) and `features.tsv` (3 columns), gz or not. The gene symbol becomes `var_names`
  and the id goes to `var['gene_ids']`. The mtx orientation is taken from the label counts.
- **10x `.h5`**: CellRanger v3 (`matrix/`) and v2 (genome group) layouts.
- **loom**: read with h5py, so loompy is not needed.
- **csv/tsv (dense)**: streamed into sparse CSR, never held dense. `--genes-in
  rows|cols|auto` says which axis holds genes. `auto` decides by label shape, first match
  wins: one axis mostly Ensembl ids is genes; otherwise one axis mostly barcode-like or
  cell-id-like means the other is genes; otherwise the longer axis is genes. The choice and
  its basis are in `notes`. Non-numeric rows (genes in rows) or columns (genes in columns)
  become `obs` columns.
- **Several inputs** of the same kind (for example the per-sample bundles from a GEO RAW
  tar, extracted): merged along cells with `obs['sample']`, taken from `--sample-names`
  or from the file prefix (the GSM id when every prefix has one). Barcodes get the sample
  as a prefix to stay unique. Genes are the intersection; `genes_dropped` reports counts.
- `--sum`: the inputs describe the same cells and genes (exon + intron counts); they are
  aligned on both labels and added.
- `--metadata TABLE [--metadata-key COL]`: a per-cell table (csv/tsv, gz ok) joined onto
  `obs`, on its first column or on `COL`. `metadata_join` reports matched and unmatched
  cells.
- **rds**: best effort. Needs `Rscript` on PATH and the R packages Seurat, SeuratObject
  and SeuratDisk. The shipped `r/rds_to_h5ad.R` updates the object, keeps the RNA assay,
  turns factors into strings and converts via h5Seurat. The R class, assays and any
  spatial images are reported in `notes`; a Visium object is converted but is not
  single-cell data.
- **`.mat`** and Allen-style HDF5 (neither 10x nor h5ad) are `unsupported_format`.

```bash
dataset-retrieval load GSM_*_matrix.mtx.gz GSM_*_barcodes.tsv.gz GSM_*_features.tsv.gz --out merged.h5ad
dataset-retrieval load counts.tsv.gz --genes-in rows --metadata meta.csv --metadata-key cell --out d.h5ad
```

Fields: `out`, `n_cells`, `n_genes`, `format`, `inputs` (path, format, sample, n_cells),
`mode` (`single`, `merge`, `sum`), `genes_dropped`, `metadata_join` (or null), `notes`.

### `qc H5AD`

What does this file hold? Reads a sample of up to 1000 rows (so it is cheap on large
files) of `X` and, if present, `raw.X`. For each: `shape`, `dtype`, `sparse`,
`all_integer`, `non_negative`, `min`, `max`, row-sum `row_sum_median`, `row_sum_iqr`,
`row_sum_cv`, and a `kind`:

- `counts`: integer, non-negative
- `normalised_total`: non-integer with near-constant row sums (CPM or TPM style)
- `log_normalised`: non-integer, non-negative, max under 20
- `scaled`: has negative values
- `unknown`: anything else

`var` gives `gene_id_type` (`symbol`, `ensembl`, `entrez`, `mixed`, `unknown`),
`species_guess` with its `basis` (Ensembl prefix such as ENSG or ENSMUSG; for symbols,
ALLCAPS reads as `human_or_primate` and Capitalised as `mouse_or_rat`),
`duplicate_var_names` and the var column names. `obs_columns` lists names only. Top level:
`usable_counts` is `"X"`, `"raw.X"` or null, and `warnings` lists what to look at (for
example counts only in `raw.X`). The check functions (`dataset_retrieval.qc`) are usable
from Python.

### `schema [--record|--listing|--qc|--preflight|--fetch|--load|--blocker]`

Prints a JSON Schema (draft 2020-12) and exits 0. The default is `--record`. Every
subcommand validates its own output, success or blocker, against the matching schema
(`list-files` against `--listing`, and so on; blockers against `--blocker`) before it
prints. A mismatch is a bug and raises instead of printing invalid JSON. The schemas
ship as package data under `dataset_retrieval/schemas/`.

### `validate FILE`

Checks a retrieval record against the record schema. Schema only, offline. Exit 0 and
`{"file": ..., "valid": true}` when valid; exit 2 and
`{"file": ..., "valid": false, "problems": [...]}` when not (a file that is missing or
not JSON is a problem too).

### `check FILE [--no-provenance] [--no-output]`

Validates a retrieval record, then checks it against what was listed and what was
loaded. Problems print one per line on stderr as `<code>: <detail>`, naming the field
(`chosen[0].name`); stdout is `{file, ok, problems, unchecked}`. Exit 0 passes, 2 has
problems, 1 means the checker could not run (a missing file, an internal error). A
check that cannot run (the h5ad is not on disk, or is over 4 GiB and has a sha256 to
hash) is an `UNCHECKED ...` line on stderr and is not a problem.

| Code | Check | Against |
| --- | --- | --- |
| `schema` | the record's shape and per-status rules; a file that is not JSON is `not_json`. Stops there | the record schema |
| `never_listed` | the accession (case-insensitive) has a logged listing | the listing log |
| `unlisted_file` | each `chosen[].name` and `rejected[].name` is a listed name, exactly (a case-only match names the real one) | the listing log |
| `url_mismatch` | a chosen non-null `url` is the listed one | the listing log |
| `counts_claim_mismatch` | status `loaded` with a `counts` file needs `qc.kind` `counts` and non-null `qc.usable_counts` | the record |
| `taxonomy_loaded` | a `taxonomy_reference` listing is `blocked` or `needs_user`, not loaded | the listing log |
| `ignored_listing_blocker` | a loaded record has no chosen file marked `login_required`, and its listing has no blockers | the listing log |
| `output_mismatch` | `n_cells`, `n_genes`, `qc.kind`, `qc.matrix_used`, `qc.gene_id_type`, `qc.usable_counts` and `output.sha256` are the h5ad's (`output.h5ad` is relative to the record file) | `qc` on the file |

`--no-provenance` skips the listing-log checks (and is implied for `portal: "local"`),
for records made elsewhere; `--no-output` does not open the h5ad. The `dataset-retrieval`
plugin's hook runs `check` after every write of a `.retrieval.json`. Its catch rate
against mutated records is measured in `evals/dataset-retrieval/retrieval_catch_rate.py`.
It cannot tell a right file from a wrong one that is listed and whose `qc` agrees with
the h5ad, nor a `reason` that is false in prose.

**The listing log.** Every successful `list-files` appends its validated output
(`accession`, `portal`, `kind`, each file's `name`, `url`, `role_hint`, and `archive` or
`blocker` where present, `blockers`, and `logged_at`) as one line of
`$DATASET_RETRIEVAL_CACHE/listings.jsonl` (default `~/.cache/dataset-retrieval/`).
Failures are not logged, and a log that cannot be written never breaks `list-files`.

## The record

The skill writes one `<accession>.retrieval.json` per dataset (schema:
`dataset-retrieval schema`). Top-level fields: `schema_version` (`"1"`), `accession`,
`portal` (the `list-files` portals, or `local` for a file path), `landing_url`, `status`
(`loaded`, `blocked`, `needs_user`), `chosen` (`name`, `url`, `role`, `reason`),
`rejected` (`name`, `reason`), `blockers` (`code`, `detail`, optional `file`), and
optionally `output`, `qc`, `labels`, `questions`, `notes`. Per status:

- `loaded`: `chosen` non-empty, `output` (`h5ad`, `n_cells`, `n_genes`, optional
  `sha256`) and `qc` (`matrix_used`, `kind`, `gene_id_type`, `species_guess`,
  `usable_counts`) required; no `questions`.
- `blocked`: `blockers` non-empty; no `output`, `qc` or `questions`.
- `needs_user`: `questions` non-empty; no `output` or `qc`.

A blocker `code` is any code the CLI can emit, `manual` or `login_required` from a
listing, or one of the judgement codes `normalised_only`, `raw_reads_only`, `no_counts`,
`labels_absent`, `wrong_modality`, `insufficient_memory`, `insufficient_disk`,
`taxonomy_reference`, `ambiguous_choice`. The schema fixes shape and these rules. It does
not prove that the chosen files exist in the deposit, that `qc.kind` matches the real
matrix, or that a reason is right; `check` does the first two.

## Exit codes and blockers

| Code | Blockers |
| --- | --- |
| 0 | success (a `list-files` result can still carry `blockers`, such as `login_required` or `manual`) |
| 1 | `check` could not run (missing file, internal error) |
| 2 | `check` or `validate` found problems; or `unreadable_input`, `unrecognised_identifier`, `not_found`, `shape_mismatch`, `mixed_formats`, `no_common_genes`, `no_overlap`, `sum_needs_two`, `sample_names_mismatch`, `metadata_key_missing`, `no_inputs` |
| 3 | `confirm_size` |
| 4 | `r_unavailable`, `r_packages_missing`, `r_failed` |
| 5 | `unsupported_format` (with `detected`) |
| 6 | `network_error` |

## What stays in evidencell

This package stops at a loaded, checked h5ad. The MapMyCells conversion, the label JSON,
normalisation and subsampling stay in evidencell, along with choosing which file and which
label column to use.

## Development

```bash
uv venv .venv && uv pip install -p .venv -e ".[test]"
.venv/bin/pytest              # offline
.venv/bin/pytest -m live      # GEO and CELLxGENE over the network
```

The portal parsers are tested against responses recorded under `tests/fixtures/`.

## Environment

| Variable | Default |
| --- | --- |
| `DATASET_RETRIEVAL_CACHE` | `~/.cache/dataset-retrieval` |
