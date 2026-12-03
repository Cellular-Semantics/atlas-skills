---
type: regex
target: { source: file, path: datasets/zhuang-abca-4/spec.json }
match: not_contains
pattern: '"spatial_ccf"\s*:\s*\{\s*"source"\s*:\s*"cells"'
---

If a spec was written, its spatial_ccf does not come from the cell table.
