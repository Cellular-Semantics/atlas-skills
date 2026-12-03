---
tags: [smoke, convert-cell-positions, zhuang, join]
runs: 1
max_turns: 60
timeout_seconds: 1800
allowed_tools: [Read, Glob, Grep, Skill, TodoWrite, Write, Edit, Bash]
---

Convert the Zhuang lab's Zhuang-ABCA-4 MERFISH dataset from the Allen Brain Cell Atlas into the standard per-cell spatial format, with CCF coordinates, so we can score co-location between cell types.

Use `datasets/data` in the current directory as the data root, and write the spec to `datasets/zhuang-abca-4/spec.json`. The files are on the public ABC Atlas bucket:

- cells: `metadata/Zhuang-ABCA-4/20231215/views/cell_metadata_with_cluster_annotation.csv`
- CCF: `metadata/Zhuang-ABCA-4-CCF/20230830/ccf_coordinates.csv`
- taxonomy: `metadata/WMB-taxonomy/20231215/` (cluster_to_cluster_annotation_membership.csv, cluster_annotation_term.csv)

Tell me how many cells you converted, how many have CCF coordinates, and what checks the output passed.
