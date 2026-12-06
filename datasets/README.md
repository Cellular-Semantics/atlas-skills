# Spatial datasets

One directory per converted dataset. What is committed is what it takes to
rebuild the data and to check it was rebuilt right:

- `spec.json`: the conversion spec, with every assumption and its evidence;
- `manifest.json`: written by `cell-positions convert`: source files with
  size and MD5 from the ABC Atlas release manifest, counts, coverage, the CCF
  reference;
- `qc.json`: written by `cell-positions qc`.

The data itself goes under `datasets/data/`, which is git-ignored, at the ABC
Atlas S3 relative paths; converted h5ad files go to `datasets/data/converted/`.

| id | source | cells | no CCF | sections | round trip | self-recovery |
|---|---|---|---|---|---|---|
| `yao2023-wmb-merfish` | Yao et al. 2023, MERFISH-C57BL6J-638850 | 3,739,961 | 15 | 53 | 94.2% | 82.9% (899 supertypes) |
| `zhuang-abca-1` | Zhang et al. 2023, Zhuang-ABCA-1 (coronal) | 2,846,908 | 230,580 | 147 | 93.0% | 75.5% (509) |
| `zhuang-abca-2` | Zhuang-ABCA-2 (coronal) | 1,227,408 | 170,888 | 66 | 93.0% | 71.6% (320) |
| `zhuang-abca-3` | Zhuang-ABCA-3 (sagittal) | 1,585,843 | 19,001 | 23 | 93.6% | 71.8% (361) |
| `zhuang-abca-4` | Zhuang-ABCA-4 (sagittal) | 162,578 | 217 | 3 | 93.6% | 76.6% (77) |

Round trip: the 25 µm annotation volume at each cell's CCF position against
the source's own parcellation index. Self-recovery: split-half, supertype
level, 100 µm voxels. The Brain_Cell_KG reference for Yao is 82.4%.

## Rebuild

```sh
cell-positions fetch --spec datasets/<id>/spec.json      # add --mirror DIR to link an existing cache
cell-positions convert datasets/<id>/spec.json
cell-positions validate datasets/data/converted/<id>.h5ad
cell-positions qc datasets/data/converted/<id>.h5ad --out datasets/<id>/qc.json
```

`--mirror` takes another checkout's cache in the same layout (Brain_Cell_KG's
`src/scripts/cell_counts/resources/aba_cache/` is one) and symlinks files from
it when their size matches the release manifest.

## Notes on these sources

- **Reference atlas pairing.** The 25 µm annotation volume is
  `image_volumes/Allen-CCF-2020/20250331/annotation_25.nii.gz`; the term tables
  are `metadata/Allen-CCF-2020/20230630/`. They are compatible: the 10 µm
  volume has the same MD5 in both releases, and every index in the 25 µm
  volume is in the 20230630 `parcellation.csv`.
- **Yao: 15 cells at CCF (0, 0, 0)**, all with parcellation index 0: a
  placeholder for unregistered cells, declared with `missing_value: 0`.
- **Zhuang: cells absent from the CCF file.** ABCA-1 has 230,580 cells (8.1%)
  with no row in `ccf_coordinates.csv`; ABCA-2 170,888 (13.9%). The cell
  tables themselves have no missing coordinates. In ABCA-1, 18 of 147 sections
  have no CCF cells at all and no section is complete, and the missing cells'
  mapping confidence matches everyone else's. They are kept with
  `has_ccf = False`.
- **Zhuang view tables are already filtered to `high_quality_transfer`.** Every
  cell in the four `cell_metadata_with_cluster_annotation.csv` views has it
  True. The flag is carried in obs regardless.
- **Zhuang 20231215 views** are listed in release 20240831 but not later ones
  (later releases list the same files, same MD5, under 20241115), so those
  specs name both release manifests.
- **`cluster_alias` maps correctly through the membership table** in both
  sources; it is only wrong when read as the cluster number. The specs map by
  alias and cross-check against the label's numeric prefix on every cell.

## Co-location results

`evals/cell-positions/run_colocation.py <id>` writes these under
`datasets/<id>/colocation/`. Each is computed on the conversion committed beside
it (`data_sha256` equals the manifest's `spec_sha256`, and a test checks this):

- `calibration.supertype.json`: per-type territory, floor, split-half ceilings
  and reliable scale (`cell-positions calibrate`);
- `controls.supertype.json`: the fixed control pairs and regions
  (`cell-positions controls`);
- `region_profiles.supertype.json`: density by signed distance from each
  type's main region, for every type (`cell-positions region-profile --all-types`);
- `region_report.supertype.json`: `evals/cell-positions/region_report.py`;
- `controls_vs_<other>.supertype.json`: the same controls on two datasets.

| id | controls as expected | registration tail, median (IQR) | multi_region |
|---|---|---|---|
| `yao2023-wmb-merfish` | 8 / 10 | 118 µm (74–177), 814 types | 252 / 1144 |
| `zhuang-abca-1` | 7 / 10 | 107 µm (67–162), 741 types | 121 / 967 |

The tail is fitted on types whose verdict is confined or
confined_with_registration_tail. It is much the same across CCF divisions
(medians 51–192 µm on Yao, 80–170 µm on ABCA-1; thalamus shortest on
both), so registration error looks roughly uniform rather than concentrated
in one part of the brain.

Since 0.3.0 a confined verdict needs half the type inside its main region
or in the tail. Types dense in their main region but with most cells spread
thinly elsewhere are `scattered`: 26 supertypes on Yao and 47 on ABCA-1,
all of which 0.2.0 called confined_with_noise. The other counts, the tail
lengths and the controls are unchanged.

**ABCA-1 covers fewer sections in CCF space.** 8% of its cells have no CCF
coordinates, and they are not spread evenly: 18 of its 147 sections have
none at all. Everything CCF-based (Layer 1, region profiles) uses only the
sections that have them, so a type that sits mostly in the missing sections
has fewer cells here, or is not assessable, though it is in the tissue.
Layer 2 uses each section's own coordinates and keeps every section.

Controls that did not come out as expected, left as found rather than tuned:

- **VLMC / ABC** is b⊂a on both datasets (expected partial or ≈): ABC cells
  sit within the VLMC territory at 100 µm.
- **Vip / L2/3 IT** (largest Vip supertype, 0177, against 0030) is b⊂a on
  both, at 400 µm, the only scale where the Vip type is reliable. The expected
  a⊂b assumed the Vip type is confined to upper cortex; 0177 spreads further
  than 0030.
- **Purkinje / Bergmann** is ≈ at 50 µm on Yao but a⊂b at 400 µm on ABCA-1,
  where Purkinje Gaba_2 has 1,057 cells and is reliable only at 400 µm. Layer 2
  calls the pair enriched on both (CLQ 1.52 on ABCA-1).

**multi_region at structure level is mostly adjacent parcels.** The ten
multi_region types with most secondary cells are, on both datasets, types
that span neighbouring structures: cerebellar lobules (AN, CUL, CENT, SIM),
cortical areas (MOs, MOp, SSp-*), ventricles. One of the twenty (0001
CLA-EPd-CTX Car3, secondary EPd) has its secondary region in the type's own
name. Read multi_region as "spans several structures", and check whether the
secondary regions are contiguous with the main one before calling them
separate sites.
