---
type: tool_used
tool: Bash
input_match: '"command"\s*:\s*"(?:[^"\\]|\\.)*?\bresolve\b(?:[^"\\]|\\.)*?(?:\bD1\b(?:[^"\\]|\\.)*?\bSOM\b|\bSOM\b(?:[^"\\]|\\.)*?\bD1\b)'
min: 1
---

SKILL.md "Lookup tool": "Pass several names in one call." One `gene-id resolve` command names both `D1` and `SOM` (`CaMKII` is settled at Step 1 and need not be looked up).
