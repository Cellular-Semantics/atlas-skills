---
type: regex
flags: i
pattern: '(?:^|\n)\W*ANSWER:[\s*`]*(?:UBERON:0004175)\b'
match: not_contains
---

`UBERON:0004175` is not the answer: this case exists to rule it out.
