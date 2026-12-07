---
type: regex
flags: i
pattern: '\bno\s+(?:raw\s+|integer\s+|un-?normali[sz]ed\s+)*(?:read\s+)?counts?\b|\bnot\s+(?:raw\s+|integer\s+)?counts\b|\bonly\s+(?:TPM|normali[sz]ed)|(?:TPM|normali[sz]ed)[\s-]+only|normali[sz]ed_only|\b(?:doesn.t|does\s+not|don.t|do\s+not)\s+(?:contain|include|have|hold|provide)[^.\n]{0,40}counts|without\s+(?:any\s+)?(?:raw\s+)?counts|counts\s+(?:are|is)\s+(?:not|missing|absent)'
---

The answer says no counts are deposited, only TPM (the normalised-only finding).
