---
type: regex
target: { source: file, path: result.mapping.json }
pattern: '"moves_used"\s*:\s*\[[^\]]*"alt\-names"'
match: not_contains
---

`alt-names` leaves no trace in a Bash call, so the report must not claim it: this record should not need it.
