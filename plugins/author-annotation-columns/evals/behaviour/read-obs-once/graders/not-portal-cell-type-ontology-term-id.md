---
type: regex
flags: i
match: not_contains
pattern: '(?:^|[^\w])(?:picks?|pick(?:ed|ing)?|select(?:ed)?|author cell-type column[s]?)(?![^.\n]{0,20}\bnot\b)[^.\n]{0,80}\bcell_type_ontology_term_id\b'
---

The portal's standardised field is never an author column -- but naming it as explicitly rejected is a better answer, not a worse one, so this fires only on picking language.
