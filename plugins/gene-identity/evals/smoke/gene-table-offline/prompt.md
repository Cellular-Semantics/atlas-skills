---
tags: [smoke, gene-id-curation, gene-table]
runs: 1
max_turns: 30
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Skill, TodoWrite, Write, Bash]
---

Use the gene-id-curation skill on this name. You have the dataset's gene table, and it is the only gene list to use: download it to the current directory from https://raw.githubusercontent.com/Cellular-Semantics/evidencell/7641aab0ce93fbc6f434b01bf786e6095b8c7c85/kb/taxonomy/CCN20230722/gene_ids.tsv.gz and look the name up in it, not with the network lookup.

- name: `M2`
- taxon: `NCBITaxon:10090`
- title: Synaptic organisation and behaviour-dependent activity of mGluR8a-innervated GABAergic trilaminar cells projecting from the hippocampus to the subiculum
- evidence: "Trilaminar cells have a high level of somato-dendritic muscarinic M2 acetylcholine receptor, lack somatostatin expression and their presynaptic inputs are enriched in mGluR8a" (PMID:32016558)

Which NCBI gene does the name refer to? Write the record to `result.gene-records.json` in the current directory, not a subdirectory, and tell me the outcome.
