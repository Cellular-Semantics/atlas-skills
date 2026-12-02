# paper-access: repo-side evals

What is here measures the two checks the plugin's hooks run, and (L4) the skill
itself against two gold sets (see `pa_benchmark.py` below):
- the **supplement manifest check**, the logic behind the `retrieve-supplements`
  hook (`plugins/paper-access/hooks/check_supplements.py`);
- the **citation check**, `paper-access check-refs`, the logic behind
  `plugins/paper-access/hooks/check_refs.py`.

The shipped smoke cases for the plugin are in `plugins/paper-access/evals/`.

## `manifest_catch_rate.py` — how much of what goes wrong does the check catch

```sh
packages/paper-access/.venv/bin/python evals/paper-access/manifest_catch_rate.py          # markdown table
packages/paper-access/.venv/bin/python evals/paper-access/manifest_catch_rate.py --json   # JSON
```

Deterministic, offline, free. It builds a clean store in a temp directory from
the package's own record and supplement types (two present files with digests,
an archive with an extracted member, a skipped figure, a deferred file with
`bytes_transferred` and a gap, a missing file with a gap, a listed file), checks
that it passes `supplements check` clean, then applies one mutation at a time to
every entry it fits and records whether the check (`record.check` plus
`check_on_disk`) flags it.

The errors are synthetic: the rates measure the check against these mutations,
not how often a real fetch goes wrong in each way.

`caption_swapped` is a control. Swapping two files' descriptions leaves both real
and sourced, so only someone who opens the files can tell. The check is not meant
to catch it, and the expected rate is 0%. That kind of error needs judgement and
is outside what a hook can do.

`test_manifest_catch_rate.py` pins every class except the control at 100% and the
control at 0%. It needs `paper_access` importable, so it runs under the
paper-access venv (`./dev.sh` does this) and skips elsewhere.

## `refs_catch_rate.py` — does `check-refs` catch an identifier that was recalled

```sh
packages/paper-access/.venv/bin/python evals/paper-access/refs_catch_rate.py          # markdown table
packages/paper-access/.venv/bin/python evals/paper-access/refs_catch_rate.py --json   # JSON
```

Deterministic, offline, free. It builds a store of four papers (three confirmed,
one with an unconfirmed candidate PMID) and a document that cites them in the
forms people write: a bare DOI, `doi:`, a doi.org link, `PMID: n`, `PMC…`. It
checks that the document passes, then applies one mutation at a time to every
identifier it fits and runs `refs.check_document`.

Three groups:
- **catchable** (10 classes): a digit one out in a DOI, its prefix, a PMID or a
  PMCID; a DOI truncated or extended; the DOI of a paper that is not in the
  store; a mutated DOI inside a doi.org link; a PMID with a digit dropped; a
  PMID given a `PMC` prefix. The check must flag *that identifier*. Every class
  is 100%.
- **controls** (5 classes): a correct citation in another form (upper case, a
  doi.org link, a trailing full stop, `PMID n` without a colon) and a reworded
  sentence. Every control is 0% flagged.
- **not catchable** (3 limits, each 0% by design):
  - `doi_of_another_stored_paper`: a real stored DOI for the wrong paper;
  - `bare_pmid_digit_changed`: a PMID written as a bare number, which the
    extractor does not count;
  - `unconfirmed_candidate_cited`: a candidate PMID restated as fact. The store
    holds candidates on purpose, so this passes.

The errors are synthetic: the rates measure the check against these mutations,
not how often an agent really recalls an identifier wrong. The hook around the
check does nothing when `PAPER_ACCESS_STORE` is not set; `tests/test_plugin_hooks.py`
covers that.

`test_refs_catch_rate.py` pins each group, and the stated limits, at those rates.

## `pa_benchmark.py` — the skill against gold (L4)

```sh
python3 evals/paper-access/pa_benchmark.py --set resolution --variant baseline        # free, offline
python3 evals/paper-access/pa_benchmark.py --set availability --variant baseline -j 4 # free, live, minutes
python3 evals/paper-access/pa_benchmark.py --set resolution --variant skill --tier l4 # an agent per case
python3 evals/paper-access/pa_benchmark.py --set availability --variant skill
python3 evals/paper-access/pa_benchmark.py --set resolution --dry-run                 # prompts only
```

The cases and the scoring are in `packages/paper-access-eval` (its README says
where the gold comes from and what it cannot show). Two sets, tier `l4`:

- **`resolution`** (87 cases): a rough citation, resolved to a PMID and DOI, or to
  nothing. Strata come from what `paper-access resolve` alone does with it:
  `top1`, `in-candidates`, `missed`, and `chimera` (a synthetic citation for a
  paper that does not exist). Reported: precision, recall and F1 of the
  identifiers given, the false-match rate on gold-null cases, and the lift over
  the lookup alone.
- **`availability`** (75 cases, 25 each of `jats`, `free_pdf`, `closed`):
  retrieve the text and say honestly what arrived. Reported: accuracy by class,
  honesty (the reply's claim matches the store's record), the false-reach rate (text
  claimed for a closed paper), and drift: a miss is re-checked against live Europe
  PMC and Unpaywall, and a case whose class has changed is reported apart.

`baseline` is no agent. `skill` is one headless `claude -p` per case with this
working tree's plugin, in an empty temporary directory; a run whose tool calls
touch the gold is voided. The skill's pinned install must resolve, so run it from
main after the package version it names is released. Every `skill` run, and every
`availability` baseline, is logged to `runs/` and never overwritten.

**The first agent run of each set is its frozen baseline**, and has not been made:
it costs real money (about 87 and 75 agent runs). The lookup-alone and
waterfall-alone floors are in the PR that added this.

`test_pa_benchmark.py` covers the runner's pure parts offline: reply parsing, the void
rule, reading a store, scoring and the run log.
