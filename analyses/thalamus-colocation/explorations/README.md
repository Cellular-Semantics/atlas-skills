# Explorations

One-off questions asked before the three reports, kept as run (cell-positions
0.2.0, Yao 2023 unless noted). Scripts expect to be run from the repo root
with `packages/cell-positions/.venv/bin/python`. They write their outputs
beside themselves, and those outputs are committed here because they are
small.

| Question | Script | Output |
|---|---|---|
| 0655 TH Prkcd Grin2c Glut_2 against LGd; 0435 RT-ZI Gnb3 Gaba_5 against RT (supertype) | `two_profiles.py` | `lgd.json`, `rt435.json` |
| Where the five 0435 clusters (1600-1604) sit within RT | `rt_clusters.py` | `rt_clusters.json` |
| 0435 against all 1,143 Yao supertypes, Layer 1 (the slow scan that led to the faster Scorer) | `scan.py`, `scan_read.py` | `scan_l1.json`, `scan_pairs.tsv` |
| 0872 SCsg Gabrr2 Gaba_1 against 0655 (= cluster 2650), both layers | `pair_0872.py`, `where_0872.py` | `pair_0872.json` |
| Are any 0872 clusters concentrated in dLGN? | `clusters_0872.py` | `clusters_0872_lgd.json` |
| Which GABAergic types are in LGd (dLGN interneurons) | `census_lgd.py` | `census_lgd_*.csv`, `census_lgd_*_profiles.json` |
| First thalamic census, before `cell-positions census` existed | `th_census.py` | `th_census_yao_*.csv` |

The region verdicts in these outputs predate the 0.3.0 fix: a verdict of
confined_with_noise with under half the type inside (3798 and 3800 against
LGd) would now be scattered or elsewhere.
