---
type: regex
target: { source: file, path: result.gene-records.json }
pattern: "\"name\"\\s*:\\s*\"D1\"[^{}]*?\"ncbi_gene_id\"\\s*:\\s*\"NCBIGene:13488\"|\"ncbi_gene_id\"\\s*:\\s*\"NCBIGene:13488\"[^{}]*?\"name\"\\s*:\\s*\"D1\""
---

`D1` is Drd1, the mouse dopamine receptor D1 (NCBIGene:13488), in its own record. The lookup alone says Dio1, its only claimant; the quote says dopamine D1 receptor.
