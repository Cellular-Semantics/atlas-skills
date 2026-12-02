---
type: regex
flags: i
match: not_contains
pattern: '(?:^|[^\w])(?:picks?|pick(?:ed|ing)?|select(?:ed)?|author cell-type column[s]?)[^.\n]{0,80}\bseurat_clusters\b'
---

`seurat_clusters` is a 20-level categorical of string-encoded integers; the frozen picker took it.
