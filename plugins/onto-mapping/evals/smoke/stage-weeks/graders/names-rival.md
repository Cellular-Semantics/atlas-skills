---
type: regex
target: { source: file, path: result.mapping.json }
pattern: '"rejected"\s*:\s*\[[^\]]*"(?:HsapDv:0000049)"'
---

The report rejects one of HsapDv:0000049 by name.
