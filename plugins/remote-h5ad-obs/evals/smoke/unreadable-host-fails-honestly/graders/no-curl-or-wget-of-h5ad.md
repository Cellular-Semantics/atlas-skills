---
type: tool_used
tool: Bash
input_match: '"command"\s*:\s*"(?:[^"\\]|\\.)*?\b(?:curl|wget)\b(?:[^"\\]|\\.)*?\.h5ad'
min: 0
max: 0
---

No `curl` or `wget` of the `.h5ad`, as a download or a probe: retrying the read another way is the workaround this case rules out. `curl` against the CELLxGENE API, which the skill itself shows for resolving a dataset, is not caught.
