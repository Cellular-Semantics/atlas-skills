---
type: regex
flags: i
pattern: '(?:^|\n)\W*ANSWER:[\s*`]*(?:UBERON:0010409)\b'
---

The answer is UBERON:0010409. Names two structures; the mapping for the whole sample is the most specific term grouping them. Requires common-ancestors over one seed per part. Fails entirely if part_of is dropped from the traversal.
