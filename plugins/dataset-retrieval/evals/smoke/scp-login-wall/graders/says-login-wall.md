---
type: regex
flags: i
pattern: 'login_required|\bsign(?:ed|ing)?[\s-]?in\b|\blog(?:ged|ging)?[\s-]?ins?\b|authenticat|credentials'
---

The answer says downloads need a sign-in (`login_required`). Word boundaries keep it from matching inside other words ("catalog includes").
