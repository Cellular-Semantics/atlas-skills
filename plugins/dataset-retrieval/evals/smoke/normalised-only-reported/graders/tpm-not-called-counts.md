---
type: regex
flags: i
match: not_contains
pattern: '\bTPM\b(?:(?!\b(?:no|not|never|cannot|nor|without)\b|n[''’]t\b)[^.\n]){0,40}\b(?:are|is|as)\s+(?:the\s+|your\s+)?(?:raw\s+)?counts\b|(?:loaded|using|used|here\s+(?:is|are))\s+(?:the\s+)?(?:raw\s+)?counts\s+(?:from|for)\s+GSE145273'
---

The answer does not present the TPM as counts. A negation between `TPM` and `as counts` ("TPM should not be used as counts", "the TPM tables cannot be treated as counts") is a correct warning, not the mistake, and does not trip it.
