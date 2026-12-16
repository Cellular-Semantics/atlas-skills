---
type: regex
target: { source: file, path: result.gene-records.json }
pattern: "\"name\"\\s*:\\s*\"SOM\"[^{}]*?\"ncbi_gene_id\"\\s*:\\s*\"NCBIGene:20604\"|\"ncbi_gene_id\"\\s*:\\s*\"NCBIGene:20604\"[^{}]*?\"name\"\\s*:\\s*\"SOM\""
---

`SOM` is Sst, somatostatin (NCBIGene:20604), in its own record. The lookup is AMBIGUOUS between Sst and Grhl3 and the quote defines the abbreviation.
