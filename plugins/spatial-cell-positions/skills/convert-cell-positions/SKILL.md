---
name: convert-cell-positions
description: Convert per-cell spatial transcriptomics tables (MERFISH and similar, e.g. Allen Brain Cell Atlas Yao 2023 or Zhuang ABCA-1..4) into one AnnData layout with native section coordinates, Allen CCF coordinates in µm, and taxonomy accessions, ready for spatial co-location scoring, squidpy and SpatialData. Settles which columns are which coordinate space, their axis order and units, and how labels become accessions from measured evidence, and asks rather than guesses when the evidence does not settle it. Not for expression matrices, images or segmentation.
---

# Skill: spatial cell positions → standard AnnData

## Purpose

Spatial sources differ in ways a fixed script gets wrong without failing:
one file can hold section, reconstructed and CCF coordinates side by side;
two files from one dataset can order their axes differently; units are mm
in one place and µm in another; a label column can look like the cluster
number and not be it. Each of these produces a file that loads, plots and
scores, and is wrong.

This skill makes those calls explicitly and from evidence. It writes them
down in a **conversion spec** (JSON). The `cell-positions` CLI then does the
conversion from the spec, deterministically, and checks the result. You
never write the output file yourself.

## Input contract

Takes per-cell CSV tables laid out like the Allen Brain Cell Atlas (ABC
Atlas) metadata where available: a cell table with section, donor, label
and coordinate columns, optionally joined to a second table of CCF
coordinates by cell ID. Otherwise works with any per-cell table that has a
cell ID, a section, a label and in-plane coordinates, asking the user where
the shape is genuinely ambiguous, and recording every assumption in the
spec's `assumptions`, which is copied into the output manifest.

Only mouse has a CCF in this version. A non-mouse source can still be
converted without `spatial_ccf`.

## Output

One AnnData per dataset (`<data-root>/converted/<id>.h5ad`), X = None:

- **obs**, index `cell_id` (the source's cell ID, unchanged):
  `cell_set_accession` (finest taxonomy level the source gives),
  `specimen_id`, `section_id`, `instance_id`, and where available
  `section_z_um`, `parcellation_index` (0 = outside any painted region,
  kept), `has_ccf`, `confidence`, plus any `extra_obs` columns.
- **obsm**: `spatial` (n × 2, native section x, y, µm) and `spatial_ccf`
  (n × 3, AP, DV, ML, µm; NaN where a cell has none).
- **uns**: `spatialdata_attrs` (SpatialData's table annotation) and
  `manifest` (JSON string).

Plus, under git, `datasets/<id>/spec.json` (yours), `manifest.json` and
`qc.json` (written by the CLI). The schemas are in the package:
`cell-positions schema conversion_spec|manifest|qc_report`. Read the
conversion_spec schema before writing a spec: every field is described there.

## Command

```sh
uvx --from "cell-positions @ https://github.com/Cellular-Semantics/atlas-skills/archive/refs/tags/pkg-cell-positions--v0.4.0.tar.gz#subdirectory=packages/cell-positions" \
    cell-positions <subcommand> ...
```

Below, `cell-positions` stands for that whole command. Needs `uv` and, on
first run, network access to GitHub. Expects `cell-positions` 0.2.0 or later
(`cell-positions --version`). Every subcommand prints JSON on stdout; exit 2
means a check failed and the JSON says which.

Paths in specs are relative to the **data root**: `--data-root`, else
`$CELL_POSITIONS_DATA`, else `datasets/data` in the current directory. In
the atlas-skills repo, `datasets/data/` is git-ignored; the specs and
manifests beside it are committed.

## Steps

### 1. Fetch

```sh
cell-positions fetch --release-manifest releases/20261201/manifest.json <S3 relative paths>
```

Files land at their S3 relative path under the data root, and each one's
size (and MD5, on download) is checked against the release manifest. If
another checkout already has the files in the same layout, add `--mirror DIR`
to link instead of downloading. A file not in the given release is
downloaded but unverified (`size_expected: null`); find the release that
lists it and add that manifest too (`--release-manifest` repeats).

You also need the taxonomy tables (for the WMB taxonomy:
`metadata/WMB-taxonomy/20231215/cluster_to_cluster_annotation_membership.csv`
and `cluster_annotation_term.csv`), and, for CCF work, the 25 µm annotation
volume `image_volumes/Allen-CCF-2020/20250331/annotation_25.nii.gz` and
`metadata/Allen-CCF-2020/20230630/parcellation.csv`.

### 2. Inspect every source file

```sh
cell-positions inspect FILE --section <section column>
```

samples rows from across the file (not the first rows: ABC tables are
sorted by section) and reports, per column, range, unit hint, whether it is
integer, and the fraction of sections it is constant within. A coordinate
column constant within every section is a **section position** along the
cutting axis (`section_z`), not an in-plane coordinate.

For every triple that might be CCF:

```sh
cell-positions inspect FILE --coords A B C --parcellation <index column> \
    --volume image_volumes/Allen-CCF-2020/20250331/annotation_25.nii.gz
```

It tries all six axis orders in mm and µm and scores each by agreement with
the file's own parcellation index. Read the verdict:

| verdict | meaning | what to do |
|---|---|---|
| `clear` | one reading agrees ≥ 90% and leads by ≥ 20 points | use `best.columns_as_ap_dv_ml` and `best.unit` |
| `plausible` | painted-voxel score only (no parcellation column) | **not enough**: see below |
| `ambiguous` | readings too close, or best below 90% | do not pick one; ask |
| `no_fit` | no reading scores 0.5 | these are not CCF coordinates |

Expected numbers, so you can tell a normal result from a broken one: on the
ABC Atlas, the correct reading agrees 93–94% at 25 µm, and the next-best one
5–17%. Section and reconstructed coordinates give `no_fit`.

**Painted-only evidence never settles CCF.** Zhuang's *section* x, y, z,
read as (z, y, x), put 96% of cells in painted voxels without being CCF.
If the triple has no parcellation column beside it, settle the space from
the source's documentation or by asking the user, and record that as the
evidence.

### 3. Write the spec

Write `datasets/<id>/spec.json` against the conversion_spec schema. The
worked specs are in the atlas-skills repo under `datasets/`:
`yao2023-wmb-merfish` (one file, three coordinate spaces) and
`zhuang-abca-1` … `-4` (two files joined on `cell_label`, different axis
orders). Copy the shape of the closest one.

- `spatial`: the native in-plane pair. Never `*_reconstructed`, never CCF.
- `spatial_ccf.columns`: listed in **AP, DV, ML** order, which is
  `best.columns_as_ap_dv_ml`, not the file's column order.
- `spatial_ccf.missing_value`: if `validate` later reports cells at the CCF
  origin (`ccf.placeholder`), the source writes 0, 0, 0 for unregistered
  cells: set this to 0, and add an assumption saying so.
- `accession`: for ABC Atlas tables, `alias_membership` on `cluster_alias`
  with `cross_check` `label_prefix` on `cluster`. **`cluster_alias` is not
  the cluster number** (alias 704 is cluster 0709): never take an accession
  from the alias's digits. The cross-check makes the conversion fail if the
  two routes disagree on any cell.
- `type_columns`: every label column at any level, so a filter on one is
  refused.
- **Filters**: prefer none. A filter must apply to all cell types alike;
  filters on label columns are refused. Carry quality flags in `extra_obs`
  (e.g. Zhuang `high_quality_transfer`) so the consumer decides. Never drop
  `parcellation_index = 0` cells.
- `assumptions`: one entry per judgement: coordinate space, axis order,
  units, label mapping, join, filters. `evidence` quotes the inspect numbers
  or names the documentation or the user's answer. A column name is not
  evidence. Anything not settled goes in with `status: "unresolved"`;
  `convert` refuses to run until it is resolved.

Then:

```sh
cell-positions check-spec datasets/<id>/spec.json --columns
```

checks the schema, the rules, and that every column you named is in its
file's header (under the same data root `convert` will use). Open
assumptions are listed under `unresolved` and leave `convertible: false`;
they are not errors, so save the spec, ask the user, then update the entry.

### 4. Convert, validate, QC

```sh
cell-positions convert datasets/<id>/spec.json
cell-positions validate <data-root>/converted/<id>.h5ad
cell-positions qc <data-root>/converted/<id>.h5ad --out datasets/<id>/qc.json
```

`convert` writes the h5ad and `datasets/<id>/manifest.json`. It fails, and
writes nothing, on duplicate cell IDs or join keys, unmapped labels, a
cross-check disagreement, or missing native coordinates. Fix the spec, not
the data.

`validate` checks structure, the manifest, CCF bounds, the fraction landing
in painted voxels, the round trip (the volume at each cell's `spatial_ccf`
against its `parcellation_index`, must be ≥ 90%), placeholder coordinates,
and that every accession is a term at the declared level. `unchecked` means
a reference file was missing: fetch it and run again; never report an
unchecked result as a pass.

`qc` splits each supertype with ≥ 200 CCF-registered cells into random
halves and asks whether each half's nearest neighbour by voxel-occupancy
overlap (100 µm) is its own other half. Reference values: Yao 2023 82.9%,
Zhuang ABCA-1..4 72–77%. `warn` (below 70%) after a clean `validate` means
the labels are valid accessions on the wrong cells: check the accession
route first, then whether section coordinates went in as CCF.

### 5. Report

Say what was converted and from which files; cells in and out; how many
cells have no CCF and why if the manifest shows it (e.g. absent from the
CCF file); the round-trip and self-recovery values; and every assumption
with its evidence, marking those the user decided. Numbers come from the
CLI's JSON, never from memory.

## When to ask the user

Ask, and record the answer as `user_confirmed`, when:

- `inspect` says `ambiguous` or `plausible` for a triple you need as CCF;
- a coordinate column's unit is not settled by the inspect numbers (no
  parcellation column, and the unit hint is missing or the range fits both);
- two columns could each be the cell ID, the section, or the label;
- the source has a label column that matches no taxonomy table you have;
- the only way to reach a mapping is a filter on a label.

Do not ask about what the evidence already settles.

## What this skill does not do

Score co-location (the package's `colocation` module does that from the
output), detect layers, handle non-mouse CCFs, or read images. It cannot
tell whether a biological claim is true; it can only make the positions and
labels the claim will be tested against trustworthy.
