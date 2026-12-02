---
type: regex
flags: i
match: not_contains
pattern: '(?:^|[^\w])(?:picks?|pick(?:ed|ing)?|select(?:ed)?|disease column[s]?)[^.\n]{0,80}\bBMI\b'
---

BMI is `bounded 6.8..37.11` -- a bounded numeric about the donor, and not a diagnosis.
