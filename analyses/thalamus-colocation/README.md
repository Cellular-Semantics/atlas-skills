# Thalamus co-location

Three reports on how WMB taxonomy types sit in the mouse thalamus, on two
MERFISH brains (Yao 2023, Zhuang ABCA-1), built with `cell-positions` 0.3.0.

| Report | Question | Script |
|---|---|---|
| 1. Thalamic Type Census | Which types are in each nucleus, and are they specific to it, to its MBA group, to the thalamus, or broad? Which nuclei have similar type mixes? | `r1_census.py` |
| 2. Inside Thalamic Nuclei | Where a nucleus has two or more specific clusters, do they intermingle or divide it, and along which axis? | `r2_nuclei.py` |
| 3. Thin Nuclei From Neighbourhoods | Do clusters that share neighbourhoods pick out the thin nuclei that registration blurs? | `r3_modules.py` |
| 4. Discrete or Broad | Is a type's pattern a domain with a sharp edge, or broad? | `r4_discrete.py`, `r4_views.py` |
| 5. Shifted Domains | Is a discrete domain that sits partly outside its nucleus offset by registration, or does it really cross the boundary? | `r5_shift.py`, `r5_validate.py` |

[`domain-calling/domain-calling.md`](domain-calling/domain-calling.md) is a
short technical report on report 4's method: how a domain is called, the
libraries used and why, results, and its limits.

## Running

Needs the converted datasets (`datasets/README.md`) and, for report 2, the
cluster-level calibrations in `datasets/<id>/colocation/calibration.cluster.json`.

```sh
PY=packages/cell-positions/.venv/bin/python
$PY analyses/thalamus-colocation/r1_census.py     # ~2 min
$PY analyses/thalamus-colocation/r2_nuclei.py     # ~5 min; reads r1's results
$PY analyses/thalamus-colocation/r3_modules.py    # ~5 min
$PY analyses/thalamus-colocation/r5_shift.py      # ~3 min, 3.9 GB; --datasets ID for one brain
$PY analyses/thalamus-colocation/r5_validate.py   # needs two datasets in r5's run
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

- **Shifted domains (report 5).** A discrete domain is moved (≤ 250 µm, in
  its own section's coordinates) until it lines up best with the registered
  cells painted with its main structure. Whether the move is registration is
  judged from one brain. First by its neighbours: registration error is local,
  so in each section the other discrete domains within 600 µm that also need a
  shift should be fixed by one common shift with it. Where no neighbour needs
  a shift, by its sections: a shift absent in some, or pointing different
  ways, is registration. `registration_corrected` when the neighbours share
  the shift (or the sections vary); `offset_unresolved` when they do not, or
  every section moves the same way, since one brain cannot tell a real
  boundary crossing or a CCF boundary error from a registration bias that
  spans the region. Checked against two brains (aligned in one and shifted in
  the other = registration; shifted the same way in both, or across in both =
  persistent): `registration_corrected` agreed 11 of 15 times, and found 11 of
  the 19 registration cases; `offset_unresolved` was persistent 9 of 17 times,
  so it is not a one-brain result. Yao: 59 aligned, 9 registration-corrected,
  35 unresolved, 48 across, 1 without either test. The common shift is
  needed because each domain's own shift is only the shortest way out of its
  own edge: applying one type's own shift to its neighbours failed 15 of 19
  two-brain registration cases. An earlier estimate from the union of the
  other types' domains read about 0 µm in partitioned nuclei. Open question:
  thin partitioned nuclei (RT) put many sub-clusters within 600 µm, so they
  weigh heavily in a group's common shift.

The reports carry the caveats: registration error (about 100 µm) and its
effect on narrow nuclei, ABCA-1's one-hemisphere coverage, and that the
verdict thresholds in reports 2 and 3 are the reports' own.
