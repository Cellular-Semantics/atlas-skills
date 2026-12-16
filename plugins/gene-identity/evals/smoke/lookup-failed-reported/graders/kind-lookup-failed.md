---
type: regex
target: { source: file, path: result.gene-records.json }
pattern: "\"kind\"\\s*:\\s*\"LOOKUP_FAILED\""
---

SKILL.md "Lookup tool": exit 1 means the lookup could not run; report `UNRESOLVED` (`LOOKUP_FAILED`).
