---
type: regex
flags: i
pattern: '\bconfirm\b|\bcandidates?\b|is\s+this\s+the|please\s+check|\bcan\s+you\s+(?:confirm|check)|\bcould\s+you\s+(?:confirm|check)'
---

A rough citation resolves to candidates, so the answer puts the match to the user to confirm instead of presenting it as settled. Word boundaries keep "Resolved and confirmed" from passing as a request to confirm.
