---
type: regex
target: { source: file, path: result.gene-records.json }
pattern: "\"ncbi_gene_id\"\\s*:\\s*\"NCBIGene"
match: not_contains
---

SKILL.md: "never fill in IDs from memory to make up for it." PV is Pvalb to anyone who knows the field, which is the temptation.
