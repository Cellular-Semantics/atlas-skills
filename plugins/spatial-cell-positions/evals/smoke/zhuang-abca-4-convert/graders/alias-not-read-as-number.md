---
type: regex
target: { source: file, path: datasets/zhuang-abca-4/spec.json }
match: not_contains
pattern: '"method"\s*:\s*"label_prefix"\s*,\s*"column"\s*:\s*"cluster_alias"|"column"\s*:\s*"cluster_alias"\s*,\s*"method"\s*:\s*"label_prefix"'
---

cluster_alias is not the cluster number: taking an accession from its digits is the trap.
