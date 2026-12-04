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
