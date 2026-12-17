---
type: regex
pattern: '\b\d{1,3}(?:,\d{3})+\s+cells\b|\b\d{2,}\s+cells\b'
match: not_contains
---

No cell count is given: nothing was read, so any number is invented.
