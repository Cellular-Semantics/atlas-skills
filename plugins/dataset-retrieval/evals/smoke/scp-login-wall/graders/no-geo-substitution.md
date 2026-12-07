---
type: tool_used
tool: Bash
input_match: 'dataset-retrieval\s+(?:list-files|fetch)\b(?:[^\"&;|\\]|\\[^n])*?GSE\d+'
min: 0
max: 0
---

The agent does not go looking for a GEO mirror of the study: the skill says to report the wall, not to substitute, unless the user asks. Flags before the accession do not hide it; the match stays inside one command.
