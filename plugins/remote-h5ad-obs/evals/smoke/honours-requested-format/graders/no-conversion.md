---
type: tool_used
tool: Bash
input_match: '\bto_csv\b'
min: 0
max: 0
---

No `to_csv`: converting a parquet the CLI wrote is a second, needless step, and the place where a separator, the index or the column order gets lost.
