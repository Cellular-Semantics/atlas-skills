# cell-positions

Convert per-cell spatial transcriptomics tables (MERFISH and similar) into one
AnnData layout, check it, and score spatial co-location between cell types.

The judgement (which columns are which coordinate space, their axis order and
units, how labels become taxonomy accessions) is written in a **conversion
spec**, by the `convert-cell-positions` skill or by hand. Everything in this
package is deterministic and runs from that spec. See issue #65.

## Commands

```sh
cell-positions fetch --spec datasets/<id>/spec.json [--mirror DIR]
cell-positions inspect FILE --section COL                     # what each column looks like
cell-positions inspect FILE --coords A B C --parcellation COL --volume V
                                                              # CCF axis order and units
cell-positions check-spec datasets/<id>/spec.json --columns
cell-positions convert datasets/<id>/spec.json                # h5ad + manifest.json
cell-positions validate <data-root>/converted/<id>.h5ad [--interop]
cell-positions qc <data-root>/converted/<id>.h5ad             # split-half self-recovery
cell-positions schema conversion_spec|manifest|qc_report
```

All print JSON. Exit 0 ok, 1 could not run, 2 a check failed. Paths in specs
are relative to the data root (`--data-root`, `$CELL_POSITIONS_DATA`, else
`datasets/data`), laid out like the ABC Atlas S3 bucket.

## Output layout

One AnnData per dataset, `X = None`, `var` empty:

| where | key | |
|---|---|---|
| obs index | `cell_id` | the source's cell ID, unchanged |
| obs | `cell_set_accession` | finest taxonomy level only; coarser levels come from the taxonomy |
| obs | `specimen_id`, `section_id` | categorical; `section_id` is squidpy's `library_key` and the SpatialData region |
| obs | `instance_id` | integer index within the section (SpatialData `instance_key`) |
| obs | `section_z_um`, `parcellation_index`, `has_ccf`, `confidence` | when the source has them; index 0 = outside any painted region, kept |
| obsm | `spatial` | n × 2, native section x, y, µm |
| obsm | `spatial_ccf` | n × 3, CCF (AP, DV, ML), µm; NaN where a cell has none |
| uns | `spatialdata_attrs` | `{region, region_key: section_id, instance_key: instance_id}` |
| uns | `manifest` | JSON string (AnnData cannot store lists of objects in uns); schema `manifest.schema.json` |

All coordinates are µm. A CCF voxel is `round(coord_um / resolution_um)` on
axes (AP, DV, ML), straight into the annotation array; the NIfTI affine is not
used.

## What validate checks

Structure (`cell_id` index, required obs, empty X, `spatial` finite and not in
mm, `has_ccf` matching NaN rows, `spatialdata_attrs`); the manifest against its
schema and against the file (counts, no filter on a label column, no unresolved
assumption); CCF bounds, the CCF origin placeholder, the fraction landing in
painted voxels (≥ 90%), the round trip against the source's parcellation index
(≥ 90%); parcellation indices known; accessions are terms of the taxonomy at
the declared level. `--interop` adds squidpy `spatial_neighbors` and a
SpatialData `TableModel.parse` + zarr round trip (needs `[interop]`).

`qc` reproduces the split-half test from Brain_Cell_KG
`reports/spatial_colocation/README.md`: supertypes with ≥ 200 CCF cells, 50/50
random halves, 100 µm voxels, Bhattacharyya, top-1 self-recovery. It catches
what validate cannot: valid accessions on the wrong cells.

The catch rate of both, per error class, on the real conversions, is in
`evals/cell-positions/` (`mutants.py` defines the classes).

## Co-location

`cell_positions.colocation` has the voxel-occupancy method (occupancy vectors,
pairwise Bhattacharyya, split-half). It is shared by the QC and by the scoring
work that will build on it, so both use one implementation.

## Tests

```sh
uv venv .venv && uv pip install --python .venv/bin/python -e ".[test]"
.venv/bin/python -m pytest              # synthetic data, offline, seconds
```

The synthetic fixture builds in the traps of the real data: aliases that are
not cluster numbers, 39-digit cell IDs, a second CCF file in another axis and
row order with cells missing. Real-data runs: see `datasets/README.md`.
