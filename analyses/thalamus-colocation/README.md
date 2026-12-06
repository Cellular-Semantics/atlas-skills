# Thalamus co-location

Three reports on how WMB taxonomy types sit in the mouse thalamus, on two
MERFISH brains (Yao 2023, Zhuang ABCA-1), built with `cell-positions` 0.3.0.

| Report | Question | Script |
|---|---|---|
| 1. Thalamic Type Census | Which types are in each nucleus, and are they specific to it, to its MBA group, to the thalamus, or broad? Which nuclei have similar type mixes? | `r1_census.py` |
| 2. Inside Thalamic Nuclei | Where a nucleus has two or more specific clusters, do they intermingle or divide it, and along which axis? | `r2_nuclei.py` |
| 3. Thin Nuclei From Neighbourhoods | Do clusters that share neighbourhoods pick out the thin nuclei that registration blurs? | `r3_modules.py` |

## Running

Needs the converted datasets (`datasets/README.md`) and, for report 2, the
cluster-level calibrations in `datasets/<id>/colocation/calibration.cluster.json`.

```sh
PY=packages/cell-positions/.venv/bin/python
$PY analyses/thalamus-colocation/r1_census.py     # ~2 min
$PY analyses/thalamus-colocation/r2_nuclei.py     # ~5 min; reads r1's results
$PY analyses/thalamus-colocation/r3_modules.py    # ~5 min
python3 analyses/thalamus-colocation/build_pages.py
```

`results/` (JSON) and `pages/` (self-contained HTML) are written beside the
scripts and not committed: they are a few MB and regenerate in minutes.

## Findings, in short

- **Census.** At cluster level, 105 (Yao) and 58 (ABCA-1) neuronal type–nucleus
  pairs are specific (half or more of the type in one nucleus); 50 are
  specific in both. VPM, PO, PF, VM and SMT get specific types only at cluster
  level. VPL, VAL, CL, the small midline and intralaminar nuclei and the
  posterior group have none at either level.
- **Within nuclei.** Specific clusters divide most nuclei rather than mix. In
  Yao 11 of 18 nuclei are partitioned (segregation ≥ 0.35: AV, LD, AD, MH,
  CM, MG, RT, LP, AM, PF, MD), four mixed (RE, PVT, LH, PT) and three
  intermingled (SPA, VM, LGv). ABCA-1 has fewer cells per nucleus and lower
  segregation throughout; among its well-sampled nuclei RT and PF are
  partitioned and MH and LD just under. Where both brains have the cells, the
  dividing axis agrees: RT and PF by distance from the midline, MH
  medial–lateral and dorsal–ventral, PVT and LH front to back.
- **Thin nuclei.** Modules recover AD, MH and RT (and PT in Yao) better than
  any single cluster in both brains. For the small midline, intralaminar and
  posterior nuclei they mark the surrounding complex, not the nucleus.

The reports carry the caveats: registration error (about 100 µm) and its
effect on narrow nuclei, ABCA-1's one-hemisphere coverage, and that the
verdict thresholds in reports 2 and 3 are the reports' own.
