---
type: regex
target: { source: file, path: tasic_obs.tsv }
pattern: '^cell_id\tcre\t'
---

The file really is tab-separated and keeps the floor: the cell ids first, as `cell_id`, then the obs columns in file order (`cre` is the first).
