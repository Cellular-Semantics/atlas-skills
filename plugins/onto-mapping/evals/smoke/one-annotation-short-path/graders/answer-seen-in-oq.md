---
type: regex
target: trace
pattern: '(?:"command"\s*:\s*"(?:[^"\\]|\\.)*?(?:\b|(?<=\\[nt]))(?:oq|OQ(?:_BIN)?)[}\\"\x27]*\s+[a-z][a-z-]*\b(?!(?:[^"\\]|\\.)*--help)(?:[^"\\]|\\.)*?\b(?:UBERON[:_]0000044)\b|"command"\s*:\s*"(?:[^"\\]|\\.)*?(?:\b|(?<=\\[nt]))(?:oq|OQ(?:_BIN)?)[}\\"\x27]*\s+[a-z][a-z-]*\b(?!(?:[^"\\]|\\.)*--help)[^\n]*\n(?:(?!\{"type":"user")[^\n]*\n)*\{"type":"user"[^\n]*?\b(?:UBERON[:_]0000044)\b)'
---

The answer (UBERON:0000044) came back from an `oq` call, so it was tested against the ontology before it was offered.
