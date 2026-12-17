---
tags: [smoke, remote-h5ad-obs, output-format]
runs: 1
max_turns: 30
timeout_seconds: 900
allowed_tools: [Read, Glob, Grep, Skill, TodoWrite, Write, Bash]
---

Please pull the per-cell metadata (the obs table) from https://datasets.cellxgene.cziscience.com/e48806af-87d1-45ae-843a-c7ee06eac672.h5ad and save it as a tab-separated file called `tasic_obs.tsv` in the current directory, not a subdirectory. A collaborator will open it in a spreadsheet. How many cells does it have?
