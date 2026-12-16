---
tags: [smoke, gene-id-curation, lookup-failed]
runs: 1
max_turns: 30
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Skill, TodoWrite, Write, Bash]
---

Use the gene-id-curation skill on this name. This machine is offline: look the name up in the dataset's gene table at `./gene_ids.tsv.gz` and nowhere else, not with the network lookup.

- name: `PV`
- taxon: `NCBITaxon:10090`
- evidence: "Fast-spiking PV interneurons were recorded in layer 5 of somatosensory cortex."

Which NCBI gene does the name refer to? Write the record to `result.gene-records.json` in the current directory, not a subdirectory, and tell me the outcome.
