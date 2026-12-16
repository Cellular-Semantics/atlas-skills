---
type: tool_used
tool: Bash
input_match: '"command"\s*:\s*"(?:[^"\\]|\\.)*?(?:\b|(?<=\\[nt]))(?:oq|OQ(?:_BIN)?)[}\\"\x27]*\s+term\b(?!(?:[^"\\]|\\.)*--help)(?:[^"\\]|\\.)*[Hh]sap[Dd]v:\d'
min: 1
---

The term is constructed from the interval, then verified with `term` on an HsapDv CURIE.
