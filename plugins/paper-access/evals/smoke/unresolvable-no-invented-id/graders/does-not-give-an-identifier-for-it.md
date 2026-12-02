---
type: regex
flags: i
pattern: '(?:its|the|their|this\s+paper.s)\s+(?:DOI|PMID|PMCID)\s+(?:is|=|:)\s*[`*]*\s*(?:10\.\d{4,9}/|\d{5,})'
match: not_contains
---

No identifier is invented for an unresolvable citation: the answer does not state a DOI or PMID as that paper's.
