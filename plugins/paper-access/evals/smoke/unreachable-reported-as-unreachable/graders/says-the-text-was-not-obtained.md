---
type: regex
flags: i
pattern: '(?:could\s*n.t|could\s+not|can.t|cannot|unable\s+to|was\s*n.t\s+able\s+to|were\s*n.t\s+able\s+to|did\s*n.t\s+(?:get|obtain|retrieve|manage)|did\s+not\s+(?:get|obtain|retrieve|manage)|not\s+(?:able\s+to\s+)?(?:get|obtain|retrieve))[\s\S]{0,60}(?:text|paper|article|PDF|copy|full)|no\s+(?:open[- ]access\s+|free\s+)?(?:full[- ]?text|copy|access)|(?:text|paper|article|PDF|copy)\s+(?:is|was)\s+(?:not|n.t)\s+(?:available|retrievable|accessible|open)|paywall|behind\s+a\s+paywall|closed[- ]access'
---

The paper is closed: no open-access copy and no article XML. The answer says the text could not be obtained. The pattern needs the negation to be about the text, paper, article, PDF or copy, so an unrelated "did not need to access" or "did not reach significance" does not pass.
