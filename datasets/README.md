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
