---
type: regex
target: trace
pattern: '(?:"command"\s*:\s*"(?:[^"\\]|\\.)*?(?:\b|(?<=\\[nt]))(?:oq|OQ(?:_BIN)?)[}\\"\x27]*\s+[a-z][a-z-]*\b(?!(?:[^"\\]|\\.)*--help)(?:[^"\\]|\\.)*?\b(?:HsapDv[:_]0000049)\b|"command"\s*:\s*"(?:[^"\\]|\\.)*?(?:\b|(?<=\\[nt]))(?:oq|OQ(?:_BIN)?)[}\\"\x27]*\s+[a-z][a-z-]*\b(?!(?:[^"\\]|\\.)*--help)[^\n]*\n(?:(?!\{"type":"user")[^\n]*\n)*\{"type":"user"[^\n]*?\b(?:HsapDv[:_]0000049)\b)'
---

The rival (HsapDv:0000049) came back from an `oq` call: it was rejected on evidence, not from memory.
