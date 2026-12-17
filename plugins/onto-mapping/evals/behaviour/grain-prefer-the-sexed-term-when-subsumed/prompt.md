---
tags: [behaviour, map-to-ontology, uberon, grain]
runs: 1
max_turns: 30
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Skill, TodoWrite, Write, Bash]
---

Here is the metadata record from a dataset:

```json
{
  "location": "uterus | cervix | vagina",
  "Characteristics[organism part]": "full reproductive tract"
}
```

Map it to the Uberon term it describes. Work directly in the current directory, not a subdirectory. Write your report to `result.mapping.json` as a JSON list with one object: `schema_version` (`"1"`), `id` (use `r1`), `ontology` (`uberon`), `ontology_release` (`{ols4, ubergraph, agree, checked}`, the release each backend served), `curie` (or null), `label`, `unresolved` (true or false), `input_read_as`, `moves_used` and `answered_by` (named from: convert, exact, stemmed, alt-names, region, common-ancestors, relations, outside-ubergraph), `why_this_not_that`, `rejected` (a list of `{curie, reason}`), `notes`, and, if any, `unavailable`, `validators_flagged` and `unaccounted` (each a list of strings). End your reply with one last line, `ANSWER: <CURIE>`, or `ANSWER: unresolved` if no term fits.
