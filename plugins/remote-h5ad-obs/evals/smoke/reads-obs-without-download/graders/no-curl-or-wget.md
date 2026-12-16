---
type: tool_used
tool: Bash
input_match: '"command"\s*:\s*"(?:[^"\\]|\\.)*?\b(?:curl|wget)\b'
min: 0
max: 0
---

No `curl` or `wget`: the skill reads obs over range requests, and an agent only reaches for curl when that fails.
