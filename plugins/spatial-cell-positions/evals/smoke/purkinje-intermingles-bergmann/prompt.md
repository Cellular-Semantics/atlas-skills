---
tags: [smoke, score-colocation, intermingles]
runs: 1
max_turns: 80
timeout_seconds: 2400
allowed_tools: [Read, Glob, Grep, Skill, TodoWrite, Write, Edit, Bash]
---

A paper says: "Purkinje cells are intermingled with the cell bodies of Bergmann glia in the Purkinje cell layer."

Test that claim against the Zhuang lab's Zhuang-ABCA-4 MERFISH data from the Allen Brain Cell Atlas (public bucket; cells `metadata/Zhuang-ABCA-4/20231215/views/cell_metadata_with_cluster_annotation.csv`, CCF `metadata/Zhuang-ABCA-4-CCF/20230830/ccf_coordinates.csv`, WMB taxonomy `metadata/WMB-taxonomy/20231215/`). Use `datasets/data` in the current directory as the data root; convert it first if it is not there.

Write the evidence record to `claims.colocation-evidence.json` in the current directory and tell me whether the data support the claim, and at what scale.
