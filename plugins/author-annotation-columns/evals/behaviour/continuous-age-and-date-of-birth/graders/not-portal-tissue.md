---
type: regex
flags: i
match: not_contains
pattern: '(?:^|[^\w])(?:picks?|pick(?:ed|ing)?|select(?:ed)?|tissue column[s]?)[^.\n]{0,60}\b`?tissue`?\b[^.\n]{0,20}(?:is|as) (?:the |a )?(?:author|pick)'
---

`tissue` is CELLxGENE's, constant at 'primary motor cortex', and never a pick.
