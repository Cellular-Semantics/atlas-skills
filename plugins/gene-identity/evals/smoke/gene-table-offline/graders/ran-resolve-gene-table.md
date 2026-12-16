---
type: tool_used
tool: Bash
input_match: '"command"\s*:\s*"(?:[^"\\]|\\.)*?\bresolve\b(?:[^"\\]|\\.)*?--gene-table'
min: 1
---

SKILL.md "Lookup tool": a caller-supplied gene table is looked up with `gene-id resolve --gene-table PATH`, offline.
