---
type: regex
target: { source: file, path: result.mapping.json }
pattern: '"moves_used"\s*:\s*\[[^\]]*"convert"'
---

`convert` leaves no trace in a Bash call, so the report must say it was used.
