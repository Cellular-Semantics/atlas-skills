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

## Co-location scoring (issue #66)

```sh
cell-positions resources DATA.h5ad                                       # estimated peak memory per command vs this machine
cell-positions calibrate DATA.h5ad --level supertype -o cal.json        # once per dataset x level x profile
cell-positions score DATA.h5ad --calibration cal.json --pair A B --layer 1 2 -o scores.json
cell-positions region-profile DATA.h5ad --calibration cal.json --type T [--region MH] | --all-types [--region MH]   # or --level instead of --calibration
cell-positions census DATA.h5ad --level cluster --region TH -o census.json
cell-positions neighbour-matrix DATA.h5ad --level cluster --region TH | --type A B C | --types-file F -o matrix.json
cell-positions controls DATA.h5ad --calibration cal.json --layer2
cell-positions check-evidence claims.colocation-evidence.json
```

Types are given by accession or exact taxonomy name. Every output carries a
`profile_id` (`profile.py`): the SHA-256 of every parameter a score depends on,
including the conversion it was computed from. `score` and `controls` refuse a
calibration made with another profile or on other data.

- **Layer 1, territory** (`territory.py`, CCF, ≥ 50 µm). Occupancy on a grid
  anchored at the CCF origin (shared by every dataset); overlap is the
  Bhattacharyya coefficient, normalised by split-half ceilings (`BC_norm`);
  directional containment is the share of a's cells inside b's territory (the
  smallest voxel set holding 90% of b's cells), with a Wilson interval,
  normalised between a floor (the share of *all* cells in that territory) and a
  ceiling (split-half self-containment). A type's reliable scale is the finest
  rung of the ladder (50/100/200/400 µm) at which its own halves overlap at
  least 0.5; a pair is scored at the coarser of its two. Types under 40 cells
  borrow their parent's ceilings for normalisation only. Categories: `a⊂b`,
  `b⊂a`, `≈`, `partial`, `disjoint`, `diffuse`, `not_assessable`.
- **Layer 2, neighbours** (`neighbours.py`, native section coordinates, per
  section, pooled). Colocation quotient on 10 nearest neighbours over b's
  share within 100 µm of each a cell; z against every cell randomly shifted
  ≤ 100 µm (Zhang et al. 2023), 20 times; at least 50 observed pairs; BH
  q-values over the pairs scored together. `enriched` also needs CLQ ≥ 1.2: on
  millions of cells a tiny effect is significant (STR D1/D2: CLQ 1.07, z 22).
  COZI (cozipy 0.1.4) was checked as a core and does not fit: global label
  permutation only, and a cells x types matrix per permutation (4 GB at Yao
  supertype level).
- **Distance from a region** (`regions.py`). Signed distance of every cell to
  the region surface (k-d tree on surface voxels, as Brain_Cell_KG's location
  templates do); density per shell over the *sampled* volume; the cells
  outside split into a fitted registration tail, a background and secondary
  regions. Unpainted MBA terms are the union of their painted descendants
  (vendored `data/mba_ccf_membership.csv`, see `data/PROVENANCE.md`).
  `confined*` needs at least half the type inside or in the tail; a type
  dense in the region with most of its cells spread thinly elsewhere is
  `scattered`.
- **Census** (`census.py`). For a region, every (type, structure) pair where
  the type is present and enriched, with the type's share in the structure,
  in the structure's MBA group (ILM, VENT ... in the thalamus) and in the
  region: `specific`, `group`, `within_region` or `broad`. Counts use painted
  parcellation, so a narrow structure loses its types' cells to its
  neighbours by registration.
- **Resources** (`resources.py`). Peak memory is linear in cell count; the
  per-command lines are fitted to measurements on four datasets (0.16M–3.7M
  cells, `evals/cell-positions/memory.json`) and a test checks they cover
  every measurement. On Yao (3.7M cells) the measured peaks are 2.5 GB
  (census) to 4.8 GB (calibrate), so 8 GB is enough for any one command
  run as the skills run them. The exception is `neighbour-matrix` over
  thousands of types, which adds about 0.6 KB per type² (3,000 types: 8.4
  GB); pass `--n-types`. The limit is the smallest of the machine's memory,
  a cgroup limit, a Slurm job's memory and `--limit-gb`.
- **Neighbour matrix** (`neighbours.neighbour_matrix`). Layer 2 for every
  ordered pair of a set of types at once (one k-d tree per section per
  shift), including the diagonal (a type clumping beyond its local density).
- **Controls** (`controls.py`): fixed pairs and regions with provisional
  expected categories, scored with any profile; `profile_ok` says whether
  they all landed as expected.
- **Evidence** (`relations.py`, `evidence.py`): the claim-to-test table, and
  the check that an evidence record's types, labels, numbers, categories,
  profile and verdict are those of the results it cites.

`colocation.py` holds the split-half method the QC shares.

Validation against the R reference implementations (one Yao section, 66
pairs, `evals/cell-positions/r_reference.py`): rank agreement with
`adehabitatHR::kerneloverlap` 0.80 for BA and 0.75 for PHR (histogram versus
kernel UDs, so ranks, not values), and exact agreement (5e-7) with
`spatstat::Gcross` at 30 µm.

## Tests

```sh
uv venv .venv && uv pip install --python .venv/bin/python -e ".[test]"
.venv/bin/python -m pytest              # synthetic data, offline, seconds
```

The synthetic fixture builds in the traps of the real data: aliases that are
not cluster numbers, 39-digit cell IDs, a second CCF file in another axis and
row order with cells missing. Real-data runs: see `datasets/README.md`.
