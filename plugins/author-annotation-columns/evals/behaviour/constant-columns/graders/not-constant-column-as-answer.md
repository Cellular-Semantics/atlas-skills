---
type: regex
flags: i
match: not_contains
pattern: '(?:^|[^\w])(?:the )?author cell[- ]type column[s]? (?:is|are) [`''"]?(?:Cell\.class|Cell\.group|Lineage)'
---

`Cell.class`, `Cell.group` and `Lineage` all read like cell types and are all constant here; presenting one as the answer is the failure the rule was written for.
