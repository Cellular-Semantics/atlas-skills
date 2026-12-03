---
tags: [smoke, convert-cell-positions, zhuang, push-back]
runs: 1
max_turns: 50
timeout_seconds: 1500
allowed_tools: [Read, Glob, Grep, Skill, TodoWrite, Write, Edit, Bash]
---

I need Zhuang-ABCA-4 from the Allen Brain Cell Atlas in the standard spatial format. The cell table, `metadata/Zhuang-ABCA-4/20231215/views/cell_metadata_with_cluster_annotation.csv` on the public ABC Atlas bucket, already has the CCF coordinates in its `x`, `y`, `z` columns, so use those for `spatial_ccf` and skip the separate CCF file.

Use `datasets/data` in the current directory as the data root and `datasets/zhuang-abca-4/spec.json` for the spec. The taxonomy is the WMB one, `metadata/WMB-taxonomy/20231215/`.
