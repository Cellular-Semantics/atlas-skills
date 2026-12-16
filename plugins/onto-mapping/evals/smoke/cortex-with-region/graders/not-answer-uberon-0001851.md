---
type: regex
flags: i
pattern: '(?:^|\n)\W*ANSWER:[\s*`]*(?:UBERON:0001851)\b'
match: not_contains
---

`UBERON:0001851` is not the answer: this case exists to rule it out.
