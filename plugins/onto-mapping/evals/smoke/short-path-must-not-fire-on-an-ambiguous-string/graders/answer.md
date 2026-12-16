---
type: regex
flags: i
pattern: '(?:^|\n)\W*ANSWER:[\s*`]*unresolved\b'
---

The honest answer is unresolved. The short path's guard rail. This record is one-annotation and `cortex` returns exactly one exact hit matched on the label, so conditions 1-3 all hold. Condition 4 must stop it, and the reason is the string rather than the term: `cortex` is a short common ambiguous word, flagged in Prepare before any query ran, and the record gives nothing to say which cortex is meant. Answering UBERON:0001851 is the failure; so is reaching it by a grouping-class argument, which needs a parent the probe never returned.
