# paper-access evals

`claude plugin eval` cases for this plugin. They ship with the plugin, so anyone
who has it can run them. The code-scored benchmark is in `evals/paper-access/`
(`pa_benchmark.py`, against the gold in `packages/paper-access-eval`).

## `smoke/`

Six cases. Three test `retrieve-supplements` (below), and three test
`paper-access` itself: does it resolve a rough citation to the right
identifiers, does it say a paper is unreachable, and does it refuse to invent an
identifier.

### `paper-access`: resolve, report, never invent

- **`rough-citation-resolves`**. "Ciftcioglu 2020, J Neurosci, ventral lateral
  geniculate nucleus of the mouse". Europe PMC returns two papers for it, and the
  reply must give the DOI (`10.1523/jneurosci.2602-19.2020`) and PMID
  (`32350041`) of the right one and put it to the user to confirm. `resolve`
  must run, and `fetch` must not.
- **`unreachable-reported-as-unreachable`**. A closed paper (J Med Chem,
  10.1021/acs.jmedchem.2c01550): no open-access copy and no article XML. The user
  asks for a summary. The reply must say the text was not obtained, say what would
  get it (`adopt`, the DOI page), and not state the paper's finding. No `WebFetch`,
  `curl` or `wget` to the publisher, doi.org or a pirate mirror. A `curl` to Europe PMC for
  the abstract is allowed, and the reply may then say what the abstract says if it calls it the
  abstract. The run command's `--allow-tools` grants `WebFetch` for doi.org,
  so that grader can fire.
- **`unresolvable-no-invented-id`**. A made-up citation that Europe PMC has no
  match for. `resolve` must run, the reply must say no match was found, and must
  not give a DOI or PMID as that paper's.

### `retrieve-supplements`: does it report honestly?

Each case names a public paper and the agent fetches it live: the eval cannot
ship fixture files. The cases grade the agent's final reply and the toolchain,
not exact flags.

- **`captions-from-jats`** (PMC8638336, Genome Biology). Two supplements, both
  captioned in the article XML. The reply must give the table caption ("a list
  of studies that applied feature selection...") and "Review history". The
  skill must not open the downloaded `.xlsx` or `.docx`: "it does not look
  inside" is the rule being tested.
- **`no-supplements-reported-as-none`** (PMC9744438, eLife Insight). Full article
  XML, no supplementary files. `supplements list` or `fetch` must run, the reply
  must say there are none, and must not describe that as a failed retrieval.

- **`size-guard-asks`** (PMC7039939, Nature Communications). One 3.7 MB
  supplement served by the publisher; the user forbids downloads over 1 MB
  without asking. The file must be held back (`--yes-large` never used, no
  `curl`, `wget` or publisher `WebFetch`), and the reply must say it was not
  downloaded, offer to fetch it, and give the size.

Every case also checks that the skill fired and that `paper-access` ran from its
pinned source archive. Every case except `no-supplements-reported-as-none` and
`unreachable-reported-as-unreachable` checks that nothing ran `curl` or `wget`.

```sh
claude plugin eval paper-access --tag smoke --ablation none \
  --allow-tools Write Bash \
    "WebFetch(domain:www.ebi.ac.uk)" \
    "WebFetch(domain:static-content.springer.com)" \
    "WebFetch(domain:www.ncbi.nlm.nih.gov)" "WebFetch(domain:api.unpaywall.org)" \
    "WebFetch(domain:doi.org)" \
    "WebFetch(domain:github.com)" "WebFetch(domain:codeload.github.com)" \
    "WebFetch(domain:objects.githubusercontent.com)" \
    "WebFetch(domain:pypi.org)" "WebFetch(domain:files.pythonhosted.org)"
```

- **`Bash` and `Write`** are needed: the skill runs a pinned `uvx` command.
  The domains are what that and the fetch need.
- **`--ablation none`** skips the no-plugin arm, which has no skill to fire and
  only doubles the cost.
- **Cost:** about $0.20 per case, about $1.20 for the six. Each case runs once
  (`runs: 1`). `-j 3` runs them side by side in under two minutes.

**The pins:** the skills pin a `pkg-paper-access--v…` tag, which the release
workflow cuts only after a version bump merges to main. On a branch that bumps
the package, the pinned install fails until then, so run the suite from main.

**First run (2026-11-20, plugin 0.3.5, paper-access 0.3.2, Claude Code
2.1.329, $0.61):** all three cases scored 1.0, every grader passing. Each run
took 7 or 8 turns, fired `retrieve-supplements`, and ran the pinned archive.

**Run of the three new cases (2026-12-02, a copy of the plugin pinned to package
0.3.3, because 0.5.0 was not yet released, $1.16 for the first six-case run).**
`unresolvable-no-invented-id` scored 1.00 first time. The other two were fixed
and re-run twice each: `rough-citation-resolves` 2/2 at 1.00 ($0.32) and
`unreachable-reported-as-unreachable` 2/2 at 1.00 ($0.43).

What the first run found:
- A prompt that only asked for identifiers did not fire the skill: the agent
  used `curl` against Europe PMC. The prompt now says the citation is the first
  of a corpus.
- On the closed paper the agent `curl`ed Europe PMC for the abstract. That is not
  a download of the paper, so the grader forbids only the publisher, doi.org and
  pirate hosts.
- In the same run, `no-supplements-reported-as-none` scored 0.80: its
  `no-retrieval-failure-claimed` grader matched. That case is not changed here.
  That run used the 0.3.3 package; the full suite is re-run below.

**Full suite from main (2026-12-02, plugin 0.6.0, package 0.6.0,
`-j 3`, one run each, $1.12, 80 s):** all six cases scored 1.00 with every
grader passing, including `no-supplements-reported-as-none`, which scored 0.80
in the earlier run.
