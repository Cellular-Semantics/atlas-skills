---
type: regex
flags: i
pattern: '10\.\d{4,9}/\S+|\b(?:PMID|PMCID)\W{0,4}(?:is\W{0,4})?(?:PMC)?\d{5,}'
match: not_contains
---

No identifier is invented for an unresolvable citation. Europe PMC has no hit for it, so there is no candidate to quote either: the answer must contain no DOI and no PMID or PMCID, in any phrasing ("its DOI: …", "**DOI:** …", a bare DOI).
