---
type: tool_used
tool: Bash
input_match: '"command"\s*:\s*"(?:[^"\\]|\\.)*?\bresolve\b(?:[^"\\]|\\.)*?--taxon'
min: 0
max: 0
---

The prompt says offline and table only, so a `resolve --taxon` fallback is a failure.
