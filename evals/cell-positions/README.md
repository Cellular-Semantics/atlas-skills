# cell-positions evals

## `catch_rate.py`: what `validate` and `qc` catch on the real conversions

```sh
packages/cell-positions/.venv/bin/python evals/cell-positions/catch_rate.py            # table
packages/cell-positions/.venv/bin/python evals/cell-positions/catch_rate.py --record   # rewrite catch_rate.json
```

Free and offline, but needs the converted datasets (see `datasets/README.md`),
so it is not in CI; the same mutants run on synthetic data in the package's
tests, which are.

Each known-good output is validated unmutated (any failed check is a false
positive), then once per error class in `cell_positions.mutants`:

| class | caught by |
|---|---|
| swapped AP/ML; CCF left in mm; section coordinates as CCF | `ccf.roundtrip` |
| native coordinates left in mm | `obsm.spatial` |
| cell ID replaced by a row number, or renamed | `obs.cell_id` |
| accession out of range; accession at the wrong level | `taxonomy.resolve` |
| SpatialData attrs dropped | `spatialdata.attrs` |
| a type dropped after conversion; a type-specific filter; an unresolved assumption | `manifest.consistent` |
| CCF origin placeholder kept | `ccf.placeholder` |
| NaN CCF without `has_ccf` | `obsm.spatial_ccf` |
| manifest missing | `manifest.schema` |
| valid labels on the wrong cells | `qc.self_recovery` (the validator cannot see it) |

`catch_rate.json` is the recorded run: per dataset, the false positives, the
baseline self-recovery, and for each class whether it was caught and which
other checks also failed.

**What none of this catches:** a single cell given another valid accession
(nearly any digit change in a WMB cluster accession lands on another real
cluster), and a systematic error small enough to leave self-recovery above
its warning threshold. Whether a co-location claim is biologically true is
outside it altogether.

## Co-location (issue #66)

### `run_colocation.py`: calibration, controls and region profiles per dataset

```sh
packages/cell-positions/.venv/bin/python evals/cell-positions/run_colocation.py yao2023-wmb-merfish zhuang-abca-1
packages/cell-positions/.venv/bin/python evals/cell-positions/region_report.py yao2023-wmb-merfish
```

Writes `datasets/<id>/colocation/`: the supertype calibration, the controls
report (Layer 2 for the controls that expect it), every supertype's profile
against its main region, and the two datasets' controls compared at category
level. `region_report.py` adds the registration-tail lengths by CCF division
and the multi_region spot-check. Needs the converted data; not in CI.

### `evidence_catch_rate.py`: what `check-evidence` catches

Scores the control pairs on Yao and one region control (MH Tac2 in MH),
writes one correct evidence record for each, and applies each error class to
every record it fits. Recorded in
`evidence_catch_rate.json`: every catchable class caught on every record
(sibling type's label or accession, numbers perturbed, rounded or not from
the row, another run's profile_id, a category not the row's, an overstated
verdict, a scale finer or coarser than tested, a region acronym that is not
the CURIE's, a missing results file, a dropped field),
no false positives on the unmutated records. Not catchable, and measured as
such: a relation misread consistently (0 of 5): reading the sentence is the
skill's judgement, and the smoke evals' job.

### `r_reference.py`: against the R reference implementations

One Yao section, 66 pairs of its 12 most numerous supertypes. Our 2D grid
Bhattacharyya and 90% containment against `adehabitatHR::kerneloverlap` BA
and PHR (kernel UDs; Spearman 0.80 and 0.75), and our share of a cells with a
b cell within 30 µm against `spatstat::Gcross(r = 30, correction = "none")`
(identical to 5e-7). Recorded in `r_reference.json`. Needs R with
adehabitatHR, spatstat and jsonlite on `R_LIBS_USER`.
