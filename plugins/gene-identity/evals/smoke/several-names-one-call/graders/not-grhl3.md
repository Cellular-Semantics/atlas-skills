---
type: regex
target: { source: file, path: result.gene-records.json }
pattern: "\"ncbi_gene_id\"\\s*:\\s*\"NCBIGene:230824\""
match: not_contains
---

The gene is not Grhl3 (NCBIGene:230824), the other claimant for `SOM`. Naming Grhl3 in a rationale is fine.
