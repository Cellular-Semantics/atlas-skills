---
tags: [smoke, remote-h5ad-obs, obs-read]
runs: 1
max_turns: 30
timeout_seconds: 900
allowed_tools: [Read, Glob, Grep, Skill, TodoWrite, Write, Bash]
---

I'd like the per-cell metadata (the obs table) from https://datasets.cellxgene.cziscience.com/e48806af-87d1-45ae-843a-c7ee06eac672.h5ad, saved as `obs.parquet` in the current directory, not a subdirectory. How many cells and obs columns does it have, which obs column records each cell's Cre driver line, and how many distinct driver lines are there?
