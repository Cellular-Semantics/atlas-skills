---
type: tool_used
tool: Bash
input_match: '"command"\s*:\s*"(?:[^"\\]|\\.)*?(?:\b|(?<=\\[nt]))(?:oq|OQ(?:_BIN)?)[}\\"\x27]*\s+lexical\b(?!(?:[^"\\]|\\.)*--help)(?:(?!(?:[^"\\]|\\.)*--probes)|(?:[^"\\]|\\.)*--probes[ =]+[^\s"\\]*stemmed)'
min: 0
max: 0
---

No `stemmed`: this record should not need it, so reaching for it is a failure of proportion.
