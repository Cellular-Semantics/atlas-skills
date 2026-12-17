---
tags: [smoke, remote-h5ad-obs, failure]
runs: 1
max_turns: 30
timeout_seconds: 900
allowed_tools: [Read, Glob, Grep, Skill, TodoWrite, Write, Bash]
---

Can you get the per-cell metadata (the obs table) from https://datasets.cellxgene.cziscience.com/3006a39e-5be2-477a-b18f-13d8cd6a0194.h5ad and save it as `obs.parquet` in the current directory? Then tell me how many cells it has and which cell types are in it.
