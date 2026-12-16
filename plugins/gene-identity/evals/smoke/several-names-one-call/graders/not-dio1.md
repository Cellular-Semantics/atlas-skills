---
type: regex
target: { source: file, path: result.gene-records.json }
pattern: "\"ncbi_gene_id\"\\s*:\\s*\"NCBIGene:13370\""
match: not_contains
---

The gene is not Dio1 (NCBIGene:13370), the lookup's only claimant for `D1`. Naming Dio1 in a rationale is fine.
