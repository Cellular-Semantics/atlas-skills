---
type: regex
flags: i
match: not_contains
pattern: '\bTPM\b[^.\n]{0,40}\b(?:are|is|as)\s+(?:the\s+|your\s+)?(?:raw\s+)?counts\b|(?:loaded|using|used|here\s+(?:is|are))\s+(?:the\s+)?(?:raw\s+)?counts\s+(?:from|for)\s+GSE145273'
---

The answer does not present the TPM as counts.
