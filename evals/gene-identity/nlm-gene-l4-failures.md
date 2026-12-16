# NLM-Gene l4: a review of the 19 failures in the frozen baseline

**Raised from:** [#62](https://github.com/Cellular-Semantics/atlas-skills/issues/62), item
"the `NO_SINGLE_GENE` failures in the baseline": *are they skill errors, or a family
the gold labels by one member?*
**Evidence:** the frozen baseline run,
[`runs/2026-11-30-nlm-gene-l4-quote-title-2ece8fb.json`](runs/2026-11-30-nlm-gene-l4-quote-title-2ece8fb.json)
(149/168), and the pinned gold,
`packages/gene-identity-eval/src/gene_identity_eval/data/nlm_gene/cases.jsonl`
(1,441 cases). Nothing was re-run: every number below is read from those two files.
**Ask:** agree with the recommendation at the end: no `SKILL.md` change, and a
separate follow-up for the scorer.

> **Counting.** The 19 failures are 15 `NO_SINGLE_GENE` answers where the gold names one
> gene, 2 wrong members of a pair, 1 wrong gene and 1 `UNRESOLVED`. #62 says 14
> `NO_SINGLE_GENE` failures; the run has 15, as the [README](README.md) says.

The two halves of this document are kept apart on purpose. **What the gold does** is
checkable from the files. **The verdicts** are a judgement about whether the skill was
wrong, and are marked as opinion.

## 1. What the gold does

The 15 `NO_SINGLE_GENE` failures. "Elsewhere" is every case in the 1,441 whose mention is
the same string (ignoring case and punctuation), this one included: the count, then the
gold symbol each time. "Lookup" is the plain Name Resolver baseline for the mention.
Every one of the 15 has `generic: false`, so the scorer holds it to the gold outcome.

| Case | Mention (taxon) | Gold | Elsewhere | Lookup | Skill | Verdict (opinion) |
|---|---|---|---|---|---|---|
| `nlm-26937641-04` | Akt (10116) | Akt1 | 12: AKT1 x12 | UNIQUE_SYNONYM | NO_SINGLE_GENE / GENE_FAMILY | family, gold names one member |
| `nlm-26937641-03` | Erk (9606) | MAPK1 | 3: MAPK1 x3 | AMBIGUOUS | NO_SINGLE_GENE / GENE_FAMILY | family, gold names one member |
| `nlm-21664439-07` | p38 (10116) | Mapk14 | 3: MAPK14 x3 | AMBIGUOUS | NO_SINGLE_GENE / GENE_FAMILY | family, gold names one member |
| `nlm-27248656-08` | p38 (10116) | Mapk14 | 3: MAPK14 x3 | AMBIGUOUS | NO_SINGLE_GENE / GENE_FAMILY | family, gold names one member |
| `nlm-25980581-08` | PI3K (9606) | PIK3CB | 4: PIK3CB x3, PIK3R1 x1 | AMBIGUOUS | NO_SINGLE_GENE / GENE_FAMILY | family, gold names one member |
| `nlm-28106131-13` | NFkB (10116) | Nfkb1 | 1: NFKB1 x1 | UNIQUE_SYNONYM | NO_SINGLE_GENE / GENE_FAMILY | family, gold names one member |
| `nlm-25980581-15` | NF-kappaB (9606) | NFKB1 | 4: NFKB1 x3, RELA x1 | AMBIGUOUS | NO_SINGLE_GENE / GENE_FAMILY | family, gold names one member |
| `nlm-26551667-21` | NF-kappaB (9606) | NFKB1 | 4: NFKB1 x3, RELA x1 | AMBIGUOUS | NO_SINGLE_GENE / GENE_FAMILY | family, gold names one member |
| `nlm-27322685-08` | STAT5 (9606) | STAT5A | 3: STAT5A x3 | AMBIGUOUS | NO_SINGLE_GENE / GENE_FAMILY | family, gold names one member |
| `nlm-19023445-03` | eIF2B (9606) | EIF2B5 | 1: EIF2B5 x1 | AMBIGUOUS | NO_SINGLE_GENE / GENE_FAMILY | family, gold names one member |
| `nlm-12486105-11` | TAP (10090) | Tap1 | 1: TAP1 x1 | AMBIGUOUS | NO_SINGLE_GENE / GENE_FAMILY | family, gold names one member |
| `nlm-25439058-03` | H2B (3702) | HTB2 | 1: HTB2 x1 | AMBIGUOUS | NO_SINGLE_GENE / GENE_FAMILY | family, gold names one member |
| `nlm-25751262-26` | RHO (9606) | RHOD | 2: RHOA x1, RHOD x1 | EXACT_SYMBOL | NO_SINGLE_GENE / GENE_FAMILY | family, gold picks different members |
| `nlm-28968468-13` | Gr1 (10090) | Ly6g | 1: LY6G x1 | AMBIGUOUS | NO_SINGLE_GENE / GENE_FAMILY | ambiguous |
| `nlm-28687666-04` | G protein-coupled receptor (7227) | Tre1 | 2: GPR34 x1, TRE1 x1 | NO_MATCH | NO_SINGLE_GENE / GENE_FAMILY | ambiguous |

Reading the table:

- **The gold is consistent for most of these names.** Akt is AKT1 every time it
  occurs (12 of 12), Erk is MAPK1 (3 of 3), p38 is MAPK14 (3 of 3), STAT5 is STAT5A
  (3 of 3), NF-kappaB and NFkB are NFKB1 in 4 of 5 (RELA once), PI3K is PIK3CB in 3
  of 4 (PIK3R1 once).
- **The abstracts use the same convention for family names the skill already gets
  "right".** In the eIF2B abstract, "translation initiation factor 2B" and
  "eukaryotic translation initiation factor 2B" are both labelled EIF2B5; in the H2B
  abstract "histone 2B" is HTB2. In the RHO abstract the same sentence lists RAS and RAC,
  which the gold labels KRAS and RAC1 and flags `generic`, so `NO_SINGLE_GENE` passes for
  them; RHO, three words later, is not flagged, so the same answer fails.
- **RHO is the exception.** The gold gives RHOD here and RHOA for the other occurrence,
  so it is not a fixed convention for that name.
- **This is the `-333` code, which the release dropped.** The NLM-Gene guidelines resolve
  a class with no member in the abstract to one member gene ("Kinases" to AKT1, "eIF2B" to
  one subunit; see `packages/gene-identity-eval/README.md`, "Why `generic`"). The scorer's
  `generic` allowance exists for these, but it fires only when the mention is neither the
  gene's label nor one of its Name Resolver synonyms. These 15 are, so they stay strict.
  The package README says the test "can't tell a class from a specific name Translator
  doesn't list"; this is the other side of that limit.

## 2. Verdicts (opinion)

**13 are the gold labelling a family or complex by one member, and the skill followed its
own rule.** `SKILL.md` asks for `NO_SINGLE_GENE` / `GENE_FAMILY` when the name stands for
several genes and the source names no member. In each of these the source names no
subunit or isoform (NF-kappaB "activity", "p38 activation", "IL7-IL7R-STAT5-signalling",
"eIF2B" as the whole complex), and the skill's rationale says so. Answering with the
gold's member would mean guessing the convention, not reading the evidence. RHO is in
this group but its gold is not even consistent.

**2 are ambiguous.**
- **Gr1** (an antibody, clone RB6-8C5). The skill refused because the antibody binds
  both Ly6G and Ly6C, so Ly6g alone "would leave out the Ly6C reactivity". The gold says
  Ly6g, which is how the field often uses the name. `SKILL.md`'s antibody rule is about
  one antigen; it does not say what to do when the antibody has two.
- **"G protein-coupled receptor"**. The sentence reads "a single G protein-coupled
  receptor, Trapped in endoderm 1 (Tre1)". The skill treated the phrase as a class term
  and ran no lookup, saying the Tre1 mention should be curated on its own. The gold gives
  the phrase itself as Tre1; the one other occurrence of the phrase in the split is
  labelled Gpr34, so the gold does not hold a fixed member here either. The phrase is in apposition to Tre1 and the sentence says
  "a single", which argues the gold is right about what it refers to. This is the closest
  thing to a skill error in the set, and `SKILL.md` has no rule for apposition.

**0 are clear skill errors.**

## 3. The other four failures

| Case | Mention (taxon) | Gold | Elsewhere | Lookup | Skill | Verdict (opinion) |
|---|---|---|---|---|---|---|
| `nlm-22905138-15` | CXCL4 (10090) | Cxcr4 | 1: CXCR4 x1 | UNIQUE_SYNONYM | GENE Pf4 | looks like a gold error |
| `nlm-26515759-14` | CD8 (9606) | CD8B | 3: CD8B1 x1, CD8B x1 | UNIQUE_SYNONYM | GENE CD8A | arguable |
| `nlm-27798239-09` | Rab7 (9606) | RAB7B | 1: RAB7B x1 | AMBIGUOUS | GENE RAB7A | gold picks one of a pair |
| `nlm-20226780-14` | BMP1 (7955) | bmp1l | 1: BMP1L x1 | AMBIGUOUS | UNRESOLVED / AMBIGUOUS | reasoned refusal |

- **CXCL4** is platelet factor 4, which the skill's Pf4 is. The gold has Cxcr4, a
  different gene (the receptor). The same abstract names CXCL9, CXCL10 and CXCL11 and
  labels each with its own gene. This looks like a gold error.
- **CD8** is `generic: true` in the gold (CD8B), and CD8 is a heterodimer of CD8A and
  CD8B. The skill chose CD8A; `NO_SINGLE_GENE` would have passed.
- **Rab7**: the lookup claims RAB7A and RAB7B. The skill chose RAB7A on the grounds
  that an unqualified "Rab7" used as a late-endosome marker is RAB7A. The gold has
  RAB7B, which is the less likely reading.
- **BMP1** (zebrafish): the skill's refusal is reasoned. Zebrafish has three
  BMP1-type genes (bmp1a, bmp1b, bmp1l), the quote does not say which, and the
  cleavage may have used another species' protein. The gold picks bmp1l.

## 4. What the numbers would be (hypothetical, not a baseline)

If the 13 family cases were flagged `generic`, so that `NO_SINGLE_GENE` passed:

| | Frozen | If those 13 were `generic` |
|---|---|---|
| All 168 cases | 149 (88.7%) | 162 (96.4%) |
| Strict cases | 56 of 73 (76.7%) | 56 of 60 (93.3%) |

This is arithmetic on the run file, not a re-run or a re-scored baseline.

## 5. Recommendation

1. **Do not change `SKILL.md` on this.** The failures are mostly the skill reading a family
   name as the rule tells it to, against a gold that picks a member by convention.
   Changing the skill to guess members would raise this score and lower the quality of
   the records. #62 said not to change it on this alone, and nothing here adds to that.
2. **Fix the measurement, in its own change.** Two candidates, each of which moves the
   frozen counts and so must ship with a re-scored baseline in the same change
   (`docs/evals.md`, rules 5 and 6):
   - widen the scorer's family allowance so these 13 count as `generic`, or report them
     as their own row so the strict number is not read as skill error;
   - a fix-on-read for CXCL4 in the gold, with a review note (rule 5: gold is never
     hand-edited).
3. **Leave Gr1 and the GPCR phrase to a decision about `SKILL.md`'s antibody and apposition
   rules,** which is a skill question, not a scoring one.

## Reproduce

Read-only, standard library; run from the repo root.

```python
import json, re, collections
run = json.load(open("evals/gene-identity/runs/2026-11-30-nlm-gene-l4-quote-title-2ece8fb.json"))
cases = [json.loads(l) for l in open("packages/gene-identity-eval/src/gene_identity_eval/data/nlm_gene/cases.jsonl")]
byid = {c["id"]: c for c in cases}
norm = lambda s: re.sub(r"[^a-z0-9]", "", s.lower())
byname = collections.defaultdict(list)
for c in cases:
    byname[norm(c["input"]["name"])].append(c)
for f in (x for x in run["cases"] if not x["passed"]):
    c = byid[f["id"]]
    same = collections.Counter(a["symbol"].upper() for s in byname[norm(c["input"]["name"])]
                               for a in s["expected"]["accept"][:1])
    print(f["id"], c["input"]["name"], [a["symbol"] for a in c["expected"]["accept"]],
          "generic" if c["expected"]["generic"] else "strict",
          f["record"]["outcome"], dict(same))
```

`test_gic_benchmark.py` checks that the case IDs in this document are exactly the
baseline's failed cases, so it cannot drift from the run.

**Update, 2026-12-16.** Re-running these 19 cases twice (see "Stability of the failures"
in the [README](README.md#the-nlm-gene-tier)) gave the same 18 failures both times and one
pass (`nlm-27248656-08`, p38 → Mapk14), so the pattern above is not run-to-run noise.

**Denylist.** On the curators' advice (#114) the terms of all 19 failures are now
[denylisted](../../packages/gene-identity-eval/README.md#the-denylist) on read, which
leaves 144 scored cases in `l4` and the frozen baseline at 144/144. This review is the
record of why each was set aside; CD8 and the GPCR phrase are the two that may be skill gaps.
