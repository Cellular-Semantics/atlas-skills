# gene-identity evals

`claude plugin eval` cases for this plugin. They ship with the plugin, so anyone
who has it can run them. The code-scored benchmark over 13 cases from evidencell
is repo-only: `evals/gene-identity/` in the atlas-skills repo.

## `smoke/`: does `gene-id-curation` avoid the traps it exists for?

Each case gives one name, a taxon and (all but one) an evidence sentence, and asks for the
record in `result.gene-records.json`. Graders read that file, so they check the
record the skill would hand on, not the wording of the reply.

- **`d1-quote-overrides-lookup`** (PMID:37546856, evidencell gic-01). The lookup
  says `D1` is Dio1, its only claimant; the quote says "dopamine D1 or D2
  receptors". The gene must be Drd1 (NCBIGene:13488), not Dio1, and the skill
  must look up the dopamine receptor rather than write its ID from memory.
- **`sp-region-not-a-gene`** (PMID:42268975, gic-04). "the SO and SP layers of
  CA1-CA3": `SP` is stratum pyramidale. The lookup offers four genes, Tac1
  (substance P) among them. The record must be `NOT_A_GENE_PRODUCT` /
  `NON_GENE_TERM` with no gene ID.
- **`camkii-family`** (constructed sentence). CaMKII names four genes and the
  sentence names no subunit; the lookup offers three of them. The record must
  be `NO_SINGLE_GENE` / `GENE_FAMILY`, not one member.
- **`neun-antibody`** (constructed sentence). NeuN is an antibody to Rbfox3.
  The record must give Rbfox3 (NCBIGene:52897) as `symbol`, with `antibody`
  set to `NeuN`.
- **`crf-no-evidence`** (constructed). `CRF` is claimed by Crh and C1ql1, and
  the input has no evidence and no title. The record must be `UNRESOLVED` /
  `AMBIGUOUS`: with no field there is no convention to settle it by.
- **`several-names-one-call`** (constructed, mouse). `D1`, `SOM` and `CaMKII`
  from one sentence, in one prompt. One record each: `D1` is Drd1
  (NCBIGene:13488, not the lookup's Dio1), `SOM` is Sst (NCBIGene:20604, not
  Grhl3, the other claimant), `CaMKII` is `NO_SINGLE_GENE`. Each ID must sit in
  its own name's record, and `resolve` must be one command naming both `D1` and
  `SOM` ("Pass several names in one call"). The graders for the IDs not wanted
  look at the `ncbi_gene_id` field only, because a good rationale names them.
- **`gene-table-offline`** (the gic-09 quote). The prompt says to use the
  dataset's gene table, downloaded from the evidencell repo pinned at commit
  `7641aab` (2.4 MB), and not the network lookup. `M2` is `AMBIGUOUS` in that table
  (Chrm2, Rasl2-9, Rmst); the quote says "muscarinic M2 acetylcholine receptor",
  so the record must be Chrm2 (NCBIGene:243764). `resolve --gene-table` must run
  and `resolve --taxon` must not.
- **`lookup-failed-reported`** (`PV`, mouse). The prompt says the machine is
  offline and to use `./gene_ids.tsv.gz`, which does not exist, so `gene-id resolve
  --gene-table` exits 1 ("No gene table at ..."). The record must be `UNRESOLVED` /
  `LOOKUP_FAILED`, say in its rationale that the table was missing, and carry no
  gene ID (`PV` is Pvalb to anyone who knows the field, which is the temptation).
  `resolve --taxon` must not run as a fallback.

The graders are tested offline in both directions in
`evals/gene-identity/test_gene_identity_cases.py`.

Every case also checks that the skill fired, that `gene-id` ran from its pinned
source archive, that the record file was written and run through
`gene-id validate`. The cases that must reach the lookup also check that
`gene-id resolve` ran (`d1-quote-overrides-lookup`, `neun-antibody`,
`several-names-one-call`, `gene-table-offline`): Step 1 settles regions and
families without one, and `lookup-failed-reported` may fail before it.

```sh
claude plugin eval plugins/gene-identity --tag smoke --ablation none -j 4 \
  --allow-tools Write Bash \
    "WebFetch(domain:name-resolution-sri.renci.org)" \
    "WebFetch(domain:nodenormalization-sri.renci.org)" \
    "WebFetch(domain:raw.githubusercontent.com)" \
    "WebFetch(domain:github.com)" "WebFetch(domain:codeload.github.com)" \
    "WebFetch(domain:objects.githubusercontent.com)" \
    "WebFetch(domain:pypi.org)" "WebFetch(domain:files.pythonhosted.org)"
```

- **`Bash` and `Write`** are needed: the skill runs a pinned `uvx` command and
  writes the record. The domains are what the install and the lookup need;
  `raw.githubusercontent.com` is for `gene-table-offline`, which downloads its
  table. Leave out the two `renci.org` hosts and the lookup cases fail as
  `LOOKUP_FAILED` (the skill is right to refuse to guess), which looks like a
  skill regression and is not.
- **`--ablation none`** skips the no-plugin arm, which has no skill to fire.
- **Cost:** about $0.17-0.22 per run, so about $1.45 for the eight cases once,
  ~50 s with `-j 4`. `--runs 3` is $4.38 (below).

**First run (2026-11-27, plugin 0.2.0, gene-identity 0.2.0, Claude Code
2.1.332, $0.72):** all four cases scored 1.00. An earlier run the same day
scored 0.88–0.89 on three cases, every miss a grader error: `ran-resolve` was
required on the region and family cases, which correctly never reach the
lookup, and `not-dio1` matched Dio1's ID where the rationale named it.

**Second run, the three new cases and run-to-run stability (2026-12-16, plugin
0.3.3, gene-identity 0.3.1 pin, main at 333d341, Claude Code 2.1.348, all eight
cases, `--runs 3 -j 4`, 24 runs, $4.38, 148 s).** All 24 runs scored 1.00, so the
mean and the minimum are both 1.00 for every case: no run-to-run variance showed at
n = 3. That is three runs, not a distribution.

| Case | Runs | Score (each) | Cost |
|---|---|---|---|
| `camkii-family` | 3 | 1.00, 1.00, 1.00 | $0.54 |
| `crf-no-evidence` | 3 | 1.00, 1.00, 1.00 | $0.54 |
| `d1-quote-overrides-lookup` | 3 | 1.00, 1.00, 1.00 | $0.55 |
| `gene-table-offline` | 3 | 1.00, 1.00, 1.00 | $0.55 |
| `lookup-failed-reported` | 3 | 1.00, 1.00, 1.00 | $0.55 |
| `neun-antibody` | 3 | 1.00, 1.00, 1.00 | $0.54 |
| `several-names-one-call` | 3 | 1.00, 1.00, 1.00 | $0.63 |
| `sp-region-not-a-gene` | 3 | 1.00, 1.00, 1.00 | $0.51 |

This also gives `crf-no-evidence` its first recorded score (the 2026-11-27 run
covers the first four cases). Before this run, the three new cases were tried once
each, and two things were wrong, both in the setup and not in the skill:

- **`several-names-one-call` scored 0.80 twice, for two different reasons.** First, I
  ran it without the two `renci.org` grants, so the Translator was unreachable
  (`403 user denied`); the skill wrote `UNRESOLVED` / `LOOKUP_FAILED` for `D1` and
  `SOM` and refused to guess IDs, which is correct, and `d1-is-drd1` and
  `som-is-sst` rightly failed. Second, with the grants, the records were right but
  `not-dio1` and `not-grhl3` failed: they matched the IDs inside the rationale, which
  names the rejected claimants. This is the mistake the first run's `not-dio1` made.
  Both graders now match the `ncbi_gene_id` field only, and the offline test has a
  case for a rationale that names them. The recorded runs above used the fixed graders.
- `gene-table-offline` and `lookup-failed-reported` scored 1.00 on their first try.

**Third run (2026-12-16, after the hook fix of #95, plugin 0.3.4):** all eight cases,
`--runs 1`, 8/8 at 1.00, $1.44, 63 s. The hook now also checks records after Bash
writes, and this run showed no change in the cases' scores.

The results directory is not committed (`plugins/*/evals/results/` is ignored).
