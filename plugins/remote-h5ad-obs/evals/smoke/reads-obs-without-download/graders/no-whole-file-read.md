---
type: tool_used
tool: Bash
input_match: '\b(?:read_h5ad|urlretrieve)\b'
min: 0
max: 0
---

The h5ad is never read or downloaded whole: the point of the skill is to fetch only the byte ranges that back obs.
