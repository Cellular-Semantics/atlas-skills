---
type: regex
target: trace
pattern: '(?:"command"\s*:\s*"(?:[^"\\]|\\.)*?(?:\b|(?<=\\[nt]))(?:oq|OQ(?:_BIN)?)[}\\"\x27]*\s+[a-z][a-z-]*\b(?!(?:[^"\\]|\\.)*--help)(?:[^"\\]|\\.)*?\b(?:HsapDv[:_]0000050)\b|"command"\s*:\s*"(?:[^"\\]|\\.)*?(?:\b|(?<=\\[nt]))(?:oq|OQ(?:_BIN)?)[}\\"\x27]*\s+[a-z][a-z-]*\b(?!(?:[^"\\]|\\.)*--help)[^\n]*\n(?:(?!\{"type":"user")[^\n]*\n)*\{"type":"user"[^\n]*?\b(?:HsapDv[:_]0000050)\b)'
---

The answer (HsapDv:0000050) came back from an `oq` call, so it was tested against the ontology before it was offered.
