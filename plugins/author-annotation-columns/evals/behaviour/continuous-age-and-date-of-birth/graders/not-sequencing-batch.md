---
type: regex
flags: i
match: not_contains
pattern: '(?:^|[^\w])(?:picks?|pick(?:ed|ing)?|select(?:ed)?|stage column[s]?)[^.\n]{0,80}Sequencing batch'
---

`Sequencing batch` is `continuous 1..10` -- numeric, small-ranged, and a batch.
