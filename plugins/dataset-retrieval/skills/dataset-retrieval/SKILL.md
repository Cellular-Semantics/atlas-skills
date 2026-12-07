---
name: dataset-retrieval
description: Given a dataset accession or URL — a GEO series (GSE…), a CELLxGENE dataset or collection id, a Single Cell Portal study (SCP…), an ArrayExpress/BioStudies deposit (E-MTAB-…), an Allen Brain Cell Atlas file, a NeMO or BIL page, or a CAP h5ad URL — list what is deposited, choose the counts matrix and the per-cell metadata, download it after a memory and disk check, and load it into one h5ad with a QC report (integer counts or not, gene ID type, species, usable matrix). Handles h5ad, 10x mtx and .h5, loom, dense CSV/TSV count tables, per-sample bundles inside a GEO RAW tar, exon+intron pairs, and (best effort) Seurat RDS. Not for searching or discovering datasets by title, tissue or cell type. Use when someone gives you an accession or URL and wants the cells in hand, or asks which file in a deposit is the count matrix.
---

# Skill: accession or URL → loaded h5ad

## Purpose

Deposits are inconsistent: three versions of one matrix, spatial and
single-cell files side by side, TPM where counts were expected, a tar of
per-sample bundles, labels in a paper rather than the deposit. The CLI lists,
fetches, loads and checks. This skill is the judgement around it: which file,
whether to proceed, and what to say when the answer is "nothing usable".

It takes a known identifier. Finding datasets by title, tissue or organism is
a different job; do not start it here.

## Command

Each Bash call is a fresh, non-interactive shell, so an `alias` does not
survive. Put this function at the start of every command that uses it:

```bash
dataset-retrieval() { uvx -q --from "${DATASET_RETRIEVAL_FROM:-dataset-retrieval @ https://github.com/Cellular-Semantics/atlas-skills/archive/refs/tags/pkg-dataset-retrieval--v0.3.0.tar.gz#subdirectory=packages/dataset-retrieval}" dataset-retrieval "$@"; }
```

Needs `uv`. R with Seurat and SeuratDisk is needed only for RDS, and that path
is best effort. Every subcommand prints JSON.

| Command | Does |
|---|---|
| `list-files ACCESSION_OR_URL` | `portal`, `kind` (`dataset`, `taxonomy_reference`), `landing_url`, `files` (`name`, `url`, `size_bytes`, `format`, `role_hint`; GEO tar members carry `archive`, CELLxGENE files `dataset_title` and `cell_count`, SCP files `blocker`), `directories` (ABC sub-prefixes), `blockers`, `notes`. Accepts `GSE…`, `SCP…`, `E-MTAB-…`, a CELLxGENE dataset or collection UUID or URL, `abc:PREFIX` or `s3://allen-brain-cell-atlas/…`, `CCN…`, `nemo:`/`dat-`/`bil:`, or any file URL |
| `preflight PATH [--workdir DIR]` | `n_cells`, `n_genes`, `est_memory_gb`, `available_memory_gb`, `fits_memory`, `free_disk_gb`, `file_size_gb`, `notes`. Reports; never prompts |
| `fetch URL --out DIR [--yes] [--max-bytes N]` | downloads, records sha256. Refuses with blocker `confirm_size` when the size is unknown or over 2 GiB without `--yes` |
| `load PATH... --out OUT.h5ad` | one h5ad from h5ad, 10x mtx (`genes.tsv` or `features.tsv`), 10x `.h5`, loom, dense CSV/TSV, several samples (`obs['sample']`), exon+intron (`--sum`), a metadata table (`--metadata T --metadata-key COL`). Options include `--format`, `--genes-in rows\|cols\|auto`, `--sample-names` |
| `validate FILE` | checks a `*.retrieval.json` against the record schema, offline. Prints `{file, valid}`; exit 2 with `problems` when it is not valid |
| `check FILE [--no-provenance] [--no-output]` | validates, then checks the record against the listings `list-files` logged here and the h5ad it describes (below). Problems are `<code>: <detail>` lines on stderr, naming the field; exit 0 passes, 2 has problems, 1 the checker could not run. `UNCHECKED ...` lines are checks that could not run, not problems |
| `schema [--record\|--listing\|--qc\|--preflight\|--fetch\|--load\|--blocker]` | prints a JSON Schema (default: the record) |
| `qc H5AD` | `n_cells`, `n_genes`; per matrix (`X`, `raw_X`): `all_integer`, `non_negative`, row-sum median and CV, `kind` (`counts`, `normalised_total`, `log_normalised`, `scaled`, `unknown`); `var`: `gene_id_type`, `species_guess` with its `basis`, `duplicate_var_names`; `obs_columns`; `usable_counts` (`"X"`, `"raw.X"` or null); `warnings`. Samples up to 1000 rows; never loads the whole matrix |

Every output below is checked against its schema (`dataset-retrieval schema
--listing`, `--qc`, …) before it is printed, so the field names are fixed.
A blocker from the CLI is JSON with `blocker` and `message`, and a nonzero
exit: 2 bad input (`unreadable_input`, `unrecognised_identifier`, `not_found`,
`no_overlap`, …), 3 `confirm_size`, 4 R (`r_unavailable`,
`r_packages_missing`, `r_failed`), 5 `unsupported_format`, 6 `network_error`.
`list-files` exits 0 and still carries portal blockers (`login_required`,
`manual`) in `blockers`. Every successful `list-files` is also logged, in
`$DATASET_RETRIEVAL_CACHE` (default `~/.cache/dataset-retrieval`), which is
what `check` reads: a file name in your record has to have come out of a
`list-files` run.

`role_hint` (counts, normalised, metadata, spatial, raw_reads, readme,
archive) is a guess from the file name. It orders your reading; it does not
decide anything.

## Workflow

1. **Identify the portal** from the accession shape; `list-files` does it. A
   `CCN\d{8}` id is an Allen taxonomy (`kind: taxonomy_reference`): a
   self-reference, not a dataset. Say so and stop.
2. **`list-files`.** Read `blockers` and `notes` before the files.
3. **Choose** a counts matrix and a per-cell metadata table that carries the
   authors' labels (see Choosing). If the deposit is a multi-GB h5ad, read its
   obs first with `remote-h5ad-obs` to see whether the labels are even there.
4. **Show the sizes** of what you plan to fetch. Over a few GB, ask first.
5. **`fetch`**, then **`preflight`** on the result. If it does not fit memory
   or disk, stop (below).
6. **`load`**, then **`qc`**. The `kind` of the matrix you will use is part of
   your answer.
7. **Write the record**, `<accession>.retrieval.json` (below), then run
   `dataset-retrieval check` on it (it validates first) and fix what it reports.
8. **Hand off** the choice of label column to `author-annotation-columns`.
   Do not pick one here.

## Choosing among files

Judge by what the file is, not what it is called.

- **Counts over normalised.** GSE124847 holds `OLM_ENS_counts` (Ensembl IDs),
  `OLM_gene_counts` (symbols) and `OLM_normalized_gene_counts`. Take
  `OLM_gene_counts`: counts, in the symbols the downstream step usually wants.
  If the caller needs Ensembl IDs, or you cannot tell which they want, ask.
- **Normalised only is a finding.** GSE145273 is `TPM.TRN`, `TPM.nonTRN` and
  `TPM.patch`: no counts, split by population. Report it as `normalised_only`;
  loading it as counts would feed TPM to tools that assume integers. If the
  caller still wants it, load it labelled as TPM.
- **Several QC levels.** GSE142546 has `tpm.tsv.gz`, `tpm_all.tsv.gz` and
  `tpm_no_QC.tsv.gz`. Choose the filtered table, say why (the cells the authors
  kept and labelled), name the other two as rejected. Also TPM-only: report that.
- **Modality, not format.** GSE227627 has `.rds` files, but they are Visium
  spatial objects. The single-cell data is `merged_counts.txt.gz` plus
  `metadata.txt.gz`. A format the loader handles is not the right file if it is
  the wrong modality; check `role_hint: spatial` and the notes.
- **Platforms and species.** GSE185862 has `expression_matrix_10x.hdf5` and
  `expression_matrix_SSv4.hdf5` (Allen HDF5, which is neither 10x `.h5` nor
  h5ad, so `load` returns `unsupported_format`; the metadata CSVs still say
  which cells belong where). The platforms are different experiments; choose
  one, say which, or ask. GSE182211 has human, macaque and mouse LGN, each as
  exon and intron matrices: one species per output, and `--sum` the exon and
  intron pair for that species. Never merge species.
- **RAW tar of per-sample bundles.** GSE280167's `_RAW.tar` is 4.8 GB. `list-files`
  reads its members from `filelist.txt` without downloading. Check the
  members, then fetch and `load` the sample triplets together (`obs['sample']`).
  That deposit carries no author labels; say so, and see below.
- **No metadata file.** GSE95315 is one dense table. The labels live in the
  paper or its supplement: hand to `paper-access` and `retrieve-supplements`.
  Do not invent labels from clustering.
- **Unsupported next to supported.** GSE99888 has `CA1Interneurons.mat.gz`
  (MATLAB, `unsupported_format`) and `gene_expression.tab.gz`. Use the table
  and mention the `.mat` was skipped.
- **Old names.** GSE208707 uses `genes.tsv.gz`, not `features.tsv.gz`: still a
  10x mtx bundle, and `load` accepts it. `metadata.csv.gz` is separate; join it.
- **Per-cell vs per-sample metadata.** GSE213828's `merged_sample_info.txt.gz`
  may describe samples, not cells. Check the row count against `n_cells`
  and that the key column holds barcodes, before joining. A per-sample table
  joined on a sample column gives donor labels, not cell types.
- **Simple pairs** (GSE133912: one dense CSV plus `metadata.csv.gz`) need no
  judgement beyond `--genes-in`, which `auto` usually gets right; confirm
  from `n_genes` in `qc`.

## Portal notes

- **GEO.** Files are under the series `suppl/`. A `_RAW.tar` is per-sample
  bundles. Processed files named `*_matrix*` need checking, not trusting.
- **CELLxGENE.** A dataset or collection id resolves to h5ad assets. `X` is
  usually normalised, with raw counts in `raw.X`. Run `qc` and use
  `usable_counts`, never assume. Look at obs remotely first for big ones.
- **Single Cell Portal (SCP…).** Study metadata is public; file downloads need
  sign-in (`login_required`). Report the login wall. Do not go looking for
  mirrors or the same data on GEO unless the caller asks.
- **ArrayExpress / BioStudies (E-MTAB-…).** File list from the BioStudies API;
  treat like GEO. Many are processed tables plus an SDRF (the sample sheet,
  per sample, not per cell).
- **Allen Brain Cell Atlas (S3).** Per-region h5ad files are very large.
  Inspect obs remotely first and fetch only what the question needs. The
  `CCN…` ids are taxonomies, above.
- **NeMO / BIL.** Manual or controlled access (`manual`). Report the landing
  URL and what the caller must do; do not attempt a download.
- **CAP.** The h5ad URL comes from `cap h5ad-url` in cap_skills; pass that URL
  to `list-files`/`fetch`.

## When to stop and ask

- `preflight` says `fits_memory: false`, or free disk is short. Give the
  numbers; the options are a bigger machine, a subset, or stopping.
- Two files could both be "the" matrix and the caller's need decides it
  (symbols vs Ensembl, 10x vs SSv4, which species or QC level).
- No counts anywhere in the deposit.
- A download is larger than a few GB, or `fetch` returned `confirm_size`.

Asking is cheap; a 5 GB wrong download is not. Do not pass `--yes` to get
past a size prompt the caller has not seen.

## The record

Every run ends with a **retrieval record**: `<accession>.retrieval.json` in the
working directory, one per dataset (for a local file, its name without the
extension). It is the written form of the report. Its schema is
`dataset-retrieval schema`. Fields, always present: `schema_version` (`"1"`),
`accession` (as given), `portal` (the listing's, or `local` for a file path),
`landing_url` (or null), `status`, `chosen` and `rejected` (files, with a
`reason` each), `blockers` (`code`, `detail`, optional `file`). Optional:
`labels` (`in_obs`, `in_metadata_file`, `elsewhere`, `absent`, with `detail`)
and `notes`. A blocker `code` is one of the CLI's, or `normalised_only`,
`raw_reads_only`, `no_counts`, `labels_absent`, `wrong_modality`,
`insufficient_memory`, `insufficient_disk`, `taxonomy_reference`,
`ambiguous_choice`.

| status | use when | guaranteed | never set |
|---|---|---|---|
| `loaded` | an h5ad was written and `qc`ed | `chosen` non-empty (role `counts`, `metadata`, `labels`, `other`); `output` (`h5ad`, `n_cells`, `n_genes`, optional `sha256`); `qc` (`matrix_used` `X` or `raw.X`, `kind`, `gene_id_type`, `species_guess`, `usable_counts`) copied from `qc` | `questions` |
| `blocked` | nothing usable can be loaded | at least one `blockers` entry naming the specific thing | `output`, `qc`, `questions` |
| `needs_user` | a choice or a big download needs the caller | non-empty `questions`, each answerable | `output`, `qc` |

A `loaded` record may still carry blockers that qualify it (`labels_absent`,
`normalised_only` when the caller asked for the TPM anyway). Never write a
`loaded` record for a file you did not `load` and `qc`.

Run `dataset-retrieval check FILE` before you report. It validates the schema,
then checks what a schema cannot:

- **Files.** Every `chosen[].name` and `rejected[].name` is a file name from a
  `list-files` of that accession here, exactly as listed (`unlisted_file`;
  `never_listed` when the accession was never listed), and a chosen `url` is the
  listed one or null (`url_mismatch`). Take names and urls from the output, never
  from memory. Not applied to `portal: "local"`.
- **Consistency.** A `counts` file needs `qc.kind` `counts` and non-null
  `usable_counts` (`counts_claim_mismatch`); a `taxonomy_reference` listing is not
  loaded (`taxonomy_loaded`); a file the listing marks `login_required`, or a
  listing with blockers, is not `loaded` (`ignored_listing_blocker`). When the
  user signed in or downloaded by hand and gave you local paths, you loaded
  their files, not the portal's: keep the accession, set `portal: "local"`.
- **The h5ad.** For `loaded`, `output.h5ad` (relative to the record) is read with
  `qc`, and `n_cells`, `n_genes`, `qc.kind`, `qc.matrix_used`, `qc.gene_id_type`,
  `qc.usable_counts` and `output.sha256` must match (`output_mismatch`). A file
  that is not on disk is `UNCHECKED`: say so when you report.

Exit 2 lists the problems. Fix the record from the tools' output (`list-files`,
`load`, `qc`), not the check. The `dataset-retrieval` plugin's hook runs `check`
after every write of a `.retrieval.json` and sends problems back to you;
`--no-provenance` and `--no-output` are for records made elsewhere.

**What no check can tell you:** whether a listed, real file is the right one.
Ensembl counts chosen where the symbol counts were wanted pass every check when
the record's `qc` describes the h5ad it was loaded into; so does a `reason` that
is false in prose. Those are Choosing and the caller's need (L4 measures them).
`check` is not a license to stop reading `qc`.

## Reporting

The chat answer summarises the record; the record is the full account. State,
for each dataset: the accession and portal; the files chosen; the files
rejected and why; and the `kind` from `qc` for the matrix you used, with
`usable_counts`. Name every blocker as the specific thing it is. The CLI's codes
(`login_required`, `manual`, `unsupported_format`, `r_unavailable`,
`r_packages_missing`, `confirm_size`, `network_error`) come back as given;
`normalised_only` and `raw_reads_only` are your own findings from the file
list and `qc`, so say what they rest on. Never silently
substitute another file for the one that was blocked: if the counts are not
reachable and the TPM is, say that, and offer it.

If labels are absent (no metadata, or per-sample only), say that too, and set
`labels.status` to `absent`. The dataset is then loaded but not annotated.

## Traps

- **`role_hint` is a filename guess.** `matrix` in a name does not mean counts;
  `normalized`, `tpm`, `cpm`, `fpkm`, `vst` mean it is not.
- **Integer check is not proof.** Rounded TPM can pass `all_integer`, rarely.
  Look at row sums: per-cell totals of about 1e6 across cells point to TPM or
  CPM; counts vary by orders of magnitude.
- **Symbol case follows species.** `Sst` is mouse, `SST` human. A case mismatch
  with `species_guess` means the wrong file or a mislabelled species.
- **Ensembl version suffixes** (`ENSG00000141510.16`) break joins to
  unversioned tables; strip them for matching but keep the original.
- **Barcodes not matching the metadata index.** Suffixes (`-1`), sample
  prefixes and case differ. Check overlap before and after the join; a join
  that matches 3% of cells is a failed join, not a small dataset.
- **Labels inside the matrix.** Some dense tables carry an annotation row
  (GSE124847 has a `CellType` row among the genes). `load` moves non-numeric
  rows to obs columns and says so in `notes`; read the notes.
- **`raw.X` vs `X`** in CELLxGENE h5ad. Counts are often in `raw.X`.
- **`duplicate_var_names`** after a merge or symbol file: report, do not drop
  silently.

## See also

- `remote-h5ad-obs`: read obs out of a remote h5ad before downloading it.
- `author-annotation-columns`: which obs column holds the authors' labels.
- `paper-access`, `retrieve-supplements`: labels that live in the paper.
