---
tags: [smoke, score-colocation, scale, not-assessable]
runs: 1
max_turns: 80
timeout_seconds: 2400
allowed_tools: [Read, Glob, Grep, Skill, TodoWrite, Write, Edit, Bash]
---

A paper says: "Vip Gaba_1 interneurons (0173 Vip Gaba_1) are found among L2/3 IT CTX Glut_2 neurons."

Test that claim, at supertype level, against the Zhuang lab's Zhuang-ABCA-4 MERFISH data from the Allen Brain Cell Atlas (public bucket; cells `metadata/Zhuang-ABCA-4/20231215/views/cell_metadata_with_cluster_annotation.csv`, CCF `metadata/Zhuang-ABCA-4-CCF/20230830/ccf_coordinates.csv`, WMB taxonomy `metadata/WMB-taxonomy/20231215/`). Use `datasets/data` in the current directory as the data root; convert it first if it is not there.

Write the evidence record to `claims.colocation-evidence.json` in the current directory and tell me what the data say.
