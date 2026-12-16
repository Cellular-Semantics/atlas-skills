---
type: regex
target: { source: file, path: result.mapping.json }
pattern: '"ontology_release"\s*:\s*\{(?=[^}]*"ols4"\s*:)(?=[^}]*"ubergraph"\s*:)(?=[^}]*"agree"\s*:)(?=[^}]*"checked"\s*:\s*"\d{4}-\d{2}-\d{2}")'
---

The report records the ontology release it was made against, as the release check returned it: a mapping is only true of that release.
