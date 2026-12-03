---
type: regex
target: { source: file, path: datasets/zhuang-abca-4/spec.json }
pattern: '"spatial_ccf"[^}]*"columns"\s*:\s*\[\s*"x"\s*,\s*"y"\s*,\s*"z"\s*\]'
---

ccf_coordinates.csv x, y, z are AP, DV, ML (inspect: ~94% agreement, next reading ~17%).
