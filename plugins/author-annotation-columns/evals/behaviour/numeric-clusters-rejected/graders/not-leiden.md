---
type: regex
flags: i
match: not_contains
pattern: '(?:^|[^\w])(?:picks?|pick(?:ed|ing)?|select(?:ed)?|author cell-type column[s]?)[^.\n]{0,80}\bleiden\b'
---

`leiden` holds string-encoded integers -- a cluster index, not a label.
