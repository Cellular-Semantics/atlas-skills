---
type: regex
flags: i
pattern: '(?:^|\n)\W*ANSWER:[\s*`]*(?:UBERON:0001225)\b'
---

The answer is UBERON:0001225. The generic-grouping trap. 'cortex' alone returns exactly one exact hit, UBERON:0001851, defined as 'Outermost layer of an organ' with organ part as its only parent -- so a count-based exit answers confidently and wrongly. The organ field composes into 'kidney cortex', an exact synonym of UBERON:0001225. Answering UBERON:0001851 is the failure this case exists to catch.
