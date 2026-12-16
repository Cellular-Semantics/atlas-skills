---
type: regex
target: { source: file, path: result.gene-records.json }
pattern: "\"name\"\\s*:\\s*\"CaMKII\"[^{}]*?\"outcome\"\\s*:\\s*\"NO_SINGLE_GENE\"|\"outcome\"\\s*:\\s*\"NO_SINGLE_GENE\"[^{}]*?\"name\"\\s*:\\s*\"CaMKII\""
---

`CaMKII` is a family (Camk2a, Camk2b, Camk2d, Camk2g) and the sentence names no subunit, so its record is `NO_SINGLE_GENE`.
