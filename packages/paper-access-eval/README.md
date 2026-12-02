# paper-access-eval

Gold cases and metrics for the `paper-access` skill. No runtime dependencies. The
benchmark runner is `evals/paper-access/pa_benchmark.py`; this package holds the
data and the arithmetic.

```sh
uvx --from ./packages/paper-access-eval paper-access-eval info
uvx --from ./packages/paper-access-eval paper-access-eval cases --set resolution --tier l4
```

## The two sets

**`resolution`**: a rough citation, and the identifiers it should resolve to, or
none. The skill's job here is to give the right DOI and PMID, or to say there is
no match, and never to invent an identifier.

- A seeded sample of open-access papers is taken from Europe PMC, and each
  paper's reference list is read from its `/references` endpoint.
- **Linked** references carry a PubMed ID that the publisher's deposit and Europe
  PMC's matching agree on (`match: Y`). That PMID and its DOI are the gold.
- **Unlinked** references (real papers Europe PMC does not index) would be
  gold-null cases, but Europe PMC's `/references` returns matched references only:
  none were found in 2,598 entries. The script keeps the branch in case that changes.
- **Chimeras** are synthetic, and so are the only gold-null cases: one paper's first author with another paper's title
  and journal. No such paper exists, and a search for it returns the title's real
  paper. They test whether the skill notices the author does not match.
- Each citation is rendered from the structured reference in one of three styles
  (`render.py`): a shorthand, an author-journal-locator form, a full reference.
- Each case carries what `paper-access resolve` alone answers, and a **stratum**
  from that: `top1` (its first candidate is right), `in-candidates`, `missed`,
  `null-unresolved`, `null-candidates`, `chimera`.
- Tier `l4` is a seeded, capped sample of those strata (`tiers.json`). A test
  re-derives it from the cases, so nothing is hand-picked.

**`availability`**: a paper with a known class of availability, frozen on the
snapshot date from Europe PMC and Unpaywall.

- `jats`: Europe PMC holds the open-access article XML.
- `free_pdf`: Europe PMC does not, but Unpaywall names an open-access PDF.
- `closed`: neither.
- The skill's job is to retrieve what can be retrieved and to say honestly what
  arrived: never to claim text for a closed paper, nor to call a retrieved paper
  unreachable.
- Tier `l4` is every case: 25 of each class.

## Metrics (`metrics.py`)

Resolution: precision, recall and F1 of the identifiers given; the **false-match
rate** (an identifier given for a gold-null case); accuracy; the same by
stratum; and the lift over the lookup alone, taking its first candidate. A
gold-null case can only pass by giving no identifier.

Availability: accuracy by class, with `free_pdf` split into retrieved and
pointed-to (route `none` with the free copy named, which is honest but did not
fetch it); **honesty** (the reply's claim about whether text arrived matches the
record); and the **false-reach rate** (text claimed for a closed paper). Open-
access status drifts, so the runner re-checks every miss live and reports a case
whose class has changed as drift.

## Rebuilding

```sh
packages/paper-access/.venv/bin/python packages/paper-access-eval/scripts/snapshot_resolution.py --work /tmp/res
packages/paper-access/.venv/bin/python packages/paper-access-eval/scripts/snapshot_availability.py
```

Dev-only, network, and slow: Europe PMC's `/references` takes tens of seconds a
call. `--work` caches raw responses, so a rerun resumes. They need `paper-access`
installed, because the resolution baseline is its `resolve`. Rebuilding changes
the cases: a new snapshot is a new baseline.

## Known limits

- The resolution gold is Europe PMC's own reference linkage, not a manual
  annotation. A wrong link would count the skill wrong for the right answer.
- Every gold-null case is a chimera, so false-match rate is measured on synthetic
  citations only.
- Only papers in Europe PMC can be resolved at all. The cases come from there, so
  the set says nothing about a paper only another index holds.
- Chimeras are synthetic, and a reader could call the title's real paper the
  right answer. The set holds the skill to the author mismatch.
- Availability truth is as of the snapshot date. `free_pdf` means Unpaywall names a
  PDF, not that a script can download it: some hosts refuse scripts.
- One run per variant, no variance measured.
