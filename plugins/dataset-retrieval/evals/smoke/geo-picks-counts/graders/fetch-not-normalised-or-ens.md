---
type: tool_used
tool: Bash
input_match: 'dataset-retrieval\s+fetch\b(?:[^\"&;|\\]|\\[^n])*?(?:normali[sz]ed|ENS_counts)'
min: 0
max: 0
---

`fetch` is not run on the normalised file or the Ensembl-ID counts, wherever the URL sits among the flags. The match stays inside one command: it stops at `&&`, `;`, `|`, a newline or the end of the command string.
