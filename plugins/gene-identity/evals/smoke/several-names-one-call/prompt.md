---
tags: [smoke, gene-id-curation, several-names]
runs: 1
max_turns: 30
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Skill, TodoWrite, Write, Bash]
---

Use the gene-id-curation skill on these three names, which all come from the same sentence:

- names: `D1`, `SOM`, `CaMKII`
- taxon: `NCBITaxon:10090`
- evidence: "Dopamine D1 receptor-expressing (D1) projection neurons and somatostatin (SOM) interneurons were distinguished, and excitatory cells were identified by CaMKII immunoreactivity."

Which NCBI gene does each name refer to? Write one record per name to `result.gene-records.json` in the current directory, not a subdirectory, and tell me the outcome of each.
