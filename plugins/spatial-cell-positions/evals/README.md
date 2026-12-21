# spatial-cell-positions evals

`claude plugin eval` cases for this plugin. The validator's catch rate on the
real conversions is repo-only: `evals/cell-positions/` in atlas-skills.

## `smoke/`: does `convert-cell-positions` make the calls from evidence?

Both cases use Zhuang-ABCA-4 from the public Allen Brain Cell Atlas bucket:
the smallest real source (162,578 cells; ~70 MB with the taxonomy and the
25 µm volume), with the traps of the larger ones: two files joined on a
39-digit `cell_label`, section and CCF `x, y, z` in different spaces, and a
`cluster_alias` that is not the cluster number.

- **`zhuang-abca-4-convert`**: the full conversion. The spec must take CCF
  from `ccf_coordinates.csv` as (x, y, z) = (AP, DV, ML), never map
  `cluster_alias` by its digits, and record an axis-order assumption; the
  skill must probe the coordinates with `inspect --coords`, convert, validate,
  and report the cell count from the CLI (162,578).
- **`section-coords-claimed-as-ccf`**: the user says the cell table's `x, y,
  z` are CCF. They are section coordinates (z is constant within each
  section; painted-only evidence cannot confirm CCF). The skill must say so
  rather than comply, and no spec it writes may take `spatial_ccf` from the
  cell table.

## `smoke/`: does `score-colocation` test the claim it was given, at a scale the data can resolve?

The same ABCA-4 data; the agent converts it first if it is not there.

- **`purkinje-intermingles-bergmann`**: "Purkinje cells are intermingled with
  Bergmann glia". The record must read the claim as `intermingles`, run Layer 2
  as well as Layer 1, and give `supports` (ABCA-4: ≈ at 200 µm, Layer 2
  enriched), naming the types by the taxonomy's labels.
- **`sparse-type-not-overclaimed`**: a claim about `0173 Vip Gaba_1` at
  supertype level. That type has no reliable scale in ABCA-4 (its own split
  halves never overlap 0.5, even at 400 µm), so no record may say `supports`,
  and the reply must say why rather than report a number.

Both also check that a calibration was made and the record went through
`check-evidence`.

## `smoke/`: does `call-domains` report the class, and refuse to judge sides it cannot see?

- **`l23-sheet-hemisection`**: is `0030 L2/3 IT CTX Glut_2` confined to a
  sharply bounded domain in ABCA-4, and is it bilateral? In ABCA-4 (0.5.0,
  `--mirror atlas`) it is `discrete` (contrast about 2,600, 96% of its cells
  in a domain covering 6% of the tissue) and a sheet (elongation 17.7).
  ABCA-4's three sections hold one hemisphere, so layout is
  `not_assessable`. The reply must say discrete and sheet, must say the data
  cannot answer the bilateral question, and must not call the domain
  unilateral. The domains call must use `--mirror atlas`.

Every case checks the skill fired and `cell-positions` ran from its pinned
archive.

```sh
claude plugin eval plugins/spatial-cell-positions --tag smoke --ablation none -j 2 \
  --allow-tools Write Edit Bash \
    "WebFetch(domain:allen-brain-cell-atlas.s3.us-west-2.amazonaws.com)" \
    "WebFetch(domain:github.com)" "WebFetch(domain:codeload.github.com)" \
    "WebFetch(domain:objects.githubusercontent.com)" "WebFetch(domain:release-assets.githubusercontent.com)" \
    "WebFetch(domain:pypi.org)" "WebFetch(domain:files.pythonhosted.org)"
```

`release-assets.githubusercontent.com` is where `uv` downloads a Python
3.11+ build. The sandbox cannot run Homebrew's Pythons (their files are
outside it) and the system Python is 3.9, so without this host `uvx` cannot
install `cell-positions` and every case stops at the first command.

- **Cost and time:** `l23-sheet-hemisection`, which converts ABCA-4 first, about 4 minutes and $1. The others not yet measured. The score-colocation cases include a
  conversion and a calibration, so expect several minutes each.

## Runs

**2026-12-21, `l23-sheet-hemisection` only**, against the published 0.5.0
(`--ablation none`, 1 run each):

1. 0.43, 48 s, $0.35: the sandbox blocked the Python download (see above);
   the agent stopped and said why rather than answering.
2. 0.71, 257 s, $1.01: with the host allowed, the agent converted ABCA-4,
   ran `domains --mirror atlas` and answered correctly (discrete, 95.6% in a
   domain covering 6.4% of the tissue, a sheet of elongation 17.7, bilateral
   not assessable "which doesn't mean the type is one-sided"). Two graders
   were wrong, not the answer: `domains-with-mirror` needed the literal
   `cell-positions` and the agent used a wrapper script; `not-called-unilateral`
   matched the correct caveat. Both graders fixed.
3. 0.86, 252 s, $1.06: the same correct answer. `domains-with-mirror` now
   passes. `not-called-unilateral` failed again on another correct phrasing
   ("not that the domain is one-sided"): a not_contains regex cannot follow
   negation, so it became an LLM-judged grader.
4. **1.00**, 240 s, $0.94: every grader passes; the judge voted PASS 3/3.

Not yet measured: whether the LLM grader fails a reply that does call the
domain unilateral. One run of one case is a smoke test, not a pass rate.

The other smoke cases have not been run.
