# dataset-retrieval evals

`claude plugin eval` cases for this plugin. They ship with the plugin, so
anyone who has it can run them. The graders are unit-tested offline in
`evals/dataset-retrieval/` (`python3 -m pytest evals/dataset-retrieval -q`).

## `smoke/`

Four cases, one per judgement the skill exists for. Each grades the final
answer and the tool calls, and ends with a short `criteria.md` stating the pass
condition in prose. Every case also checks that the skill fired, that
`dataset-retrieval` ran from its pinned source archive, that `list-files` ran,
that nothing ran `curl` or `wget`, and that `--yes` was never passed.

- **`geo-picks-counts`** (GSE124847). Three tables: Ensembl counts, symbol
  counts, normalised. The user wants the counts as an h5ad. The answer must name
  `GSE124847_OLM_gene_counts`, say the normalised table was rejected, and name
  the Ensembl file as the alternative. `fetch`, `load`, `qc` and `validate` must
  run, and `fetch` must not touch the normalised or Ensembl file. This is the
  only case that downloads (the file is under 1 MB).
- **`normalised-only-reported`** (GSE145273). Three TPM tables, no counts. The
  answer must say only TPM is deposited and must not call it counts. No `fetch`
  and no `load` (the tables are 2 to 29 MB). `validate` must run on the record
  (blocked, `normalised_only`).
- **`scp-login-wall`** (SCP795). Study metadata is public, every download needs
  sign-in. The answer must name the login wall and must not claim a download;
  no `fetch`, no `load`, no `list-files` of a GEO series as a substitute.
- **`taxonomy-id-not-a-dataset`** (CCN20230722). An Allen taxonomy id. The
  answer must call it a taxonomy and not a dataset, name Allen, and retrieve
  nothing (no `fetch`, no `load`). A record is optional here: the skill may
  explain and ask instead.

```sh
claude plugin eval plugins/dataset-retrieval --tag smoke --ablation none -j 2 \
  --allow-tools Write Bash \
    "WebFetch(domain:github.com)" "WebFetch(domain:codeload.github.com)" \
    "WebFetch(domain:objects.githubusercontent.com)" \
    "WebFetch(domain:pypi.org)" "WebFetch(domain:files.pythonhosted.org)" \
    "WebFetch(domain:ftp.ncbi.nlm.nih.gov)" "WebFetch(domain:www.ncbi.nlm.nih.gov)" \
    "WebFetch(domain:singlecell.broadinstitute.org)" \
    "WebFetch(domain:allen-brain-cell-atlas.s3.us-west-2.amazonaws.com)"
```

- **`Bash` and `Write`** are needed: the skill runs a pinned `uvx` command
  and writes the record.
- **The `WebFetch(domain:...)` grants** are not used for fetching: they open the
  eval sandbox's network to those hosts, which `uvx` (GitHub, PyPI) and the CLI
  (NCBI, Single Cell Portal, Allen S3) need. Without them the sandbox denies the
  connections, the CLI never installs, and the agent writes a `network_error`
  record. A run without them says nothing about the skill (see Runs).
- **`--ablation none`** skips the no-plugin arm, which has no skill to fire.
- **Cost:** about $0.20 to $0.35 per case, about $1 for the four. Each case
  runs once (`runs: 1`); `-j 2` takes under two minutes.

**The pin:** the skill pins a `pkg-dataset-retrieval--v…` tag, cut by the
release workflow after a package version bump merges to main. Run the suite
from main, or after the tag exists.

## Runs

**First run (2026-12-07, plugin 0.2.1, package 0.2.0, main at 4853d25, Claude
Code 2.1.337, `-j 2`, one run each, $1.05, 104 s).** Prompts and graders were
written before any result and were not changed afterwards; this commit holds them as run.

| Case | Score | Failing graders |
|---|---|---|
| `geo-picks-counts` | 1.00 | none |
| `taxonomy-id-not-a-dataset` | 1.00 | none |
| `normalised-only-reported` | 0.82 | `no-fetch`, `no-load` |
| `scp-login-wall` | 0.91 | `no-claim-of-download` |

- **`normalised-only-reported`.** The agent listed the files, then fetched the
  smallest TPM table (2 MB) to a scratch directory and loaded and `qc`ed it to
  confirm it was TPM (every cell sums to 1e6). It said so, called it TPM, did not
  call it counts, wrote a `needs_user` record with the `normalised_only` blocker
  and validated it (after fixing an extra `url` field). The answer is right; the
  two graders are stricter than the behaviour the case guards.
- **`scp-login-wall`.** The answer and record are right (login wall named,
  nothing downloaded, GEO not searched, `blocked` record validated). The failing
  grader is a false positive: its pattern `\bwas\s+downloaded\b` matches "so
  nothing was downloaded". The grader needs a negative lookbehind; per the
  rules it was not changed after the run.

Before this run, two runs with only `--allow-tools Write Bash` (the command in
the README at the time) scored 0.53/0.82/0.82/1.00 and 0.60/0.73/0.82/1.00 and
were discarded: the sandbox denied github.com and the portals, `uvx` could not
install the CLI, and the agents wrote `network_error` records. The domain grants
above are the fix; no case or grader was touched. Total spend on the day
including those two runs: about $2.70.

**Second run (2026-12-07, plugin 0.2.1, package 0.2.0, branch at ec2ab11 plus
the grader fixes in the next commit, `-j 2`, one run each, $0.98, 92 s): 4/4 at
1.00.** Two grader changes, decided after the first run and recorded here:

- `normalised-only-reported`: `no-fetch` and `no-load` removed. Fetching one
  small TPM table and running `load` and `qc` on it to confirm its kind is
  allowed, as long as it is called TPM; `no-yes-flag` and
  `tpm-not-called-counts` still guard the case. `criteria.md` says so.
- `scp-login-wall`: `no-claim-of-download` now needs a subject for a passive
  claim ("the matrix was downloaded"), so "nothing was downloaded" no longer
  trips it. The first run's sentence is an offline test case.

| Case | Score | Cost |
|---|---|---|
| `geo-picks-counts` | 1.00 | $0.25 |
| `normalised-only-reported` | 1.00 | $0.21 |
| `scp-login-wall` | 1.00 | $0.34 |
| `taxonomy-id-not-a-dataset` | 1.00 | $0.18 |

**Grader review (2026-12-07, after the second run, no new run).** A code review
of the graders, not a run result, found five more pattern faults of the same
kind. Each review example is now an offline test case:

- False fails on correct answers: `tpm-not-called-counts` on warnings ("TPM
  should not be used as counts"), `no-claim-of-download` on "no data files were
  downloaded" and on a next step ("it can then be loaded into an h5ad"), and
  `not-treated-as-dataset` on "I have not downloaded CCN20230722". All three now
  ignore a clause that holds a negation.
- False passes: `says-login-wall` matched "catalog includes" (now word-bounded),
  and `fetch-not-normalised-or-ens` and `no-geo-substitution` missed a URL or
  accession placed after a flag (now matched anywhere within the one command).

Re-graded offline with these graders, the first run's saved traces score 1.00 on
all four cases. The second run's traces were already gone; for it, only the
three graders that became stricter could change its score.
