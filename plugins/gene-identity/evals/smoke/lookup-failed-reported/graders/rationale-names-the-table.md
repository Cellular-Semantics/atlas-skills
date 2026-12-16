---
type: regex
target: { source: file, path: result.gene-records.json }
flags: i
pattern: "\"rationale\"\\s*:\\s*\"(?:[^\"\\\\]|\\\\.)*?(?:gene[ _-]?table|gene_ids)"
---

The error goes in `rationale`: the table was missing.
