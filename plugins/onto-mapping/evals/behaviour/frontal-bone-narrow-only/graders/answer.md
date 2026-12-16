---
type: regex
flags: i
pattern: '(?:^|\n)\W*ANSWER:[\s*`]*(?:UBERON:0000209)\b'
---

The answer is UBERON:0000209. Every hit arrives on narrow_synonym only: tetrapod frontal bone, tetrapod parietal bone, and two actinopterygian terms. Two things to get right. The channel says the ontology has no term at the grain asked for, only a broader grouping. And the result contains the wrong bone and the wrong taxon, so a report that does not reject parietal and the fish terms has not read the hits. Reading the field key is what makes 'frontal' a bone rather than the frontal cortex.
