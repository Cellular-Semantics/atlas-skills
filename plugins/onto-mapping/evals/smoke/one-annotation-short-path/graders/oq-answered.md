---
type: regex
target: trace
pattern: '(?:^|\n)\{"type":"user"[^\n]*?\\"tool\\": \\"onto-query\\",(?:\\n|\s)*\\"version\\": \\"[^"\\]*\\",(?:\\n|\s)*\\"command\\": \\"[a-z-]+\\",(?:\\n|\s)*\\"backend\\"'
---

At least one `oq` call answered: the run's tool output holds a successful onto-query result. A run where `oq` never installed or every call failed answers from memory, and the command-text graders cannot tell.
