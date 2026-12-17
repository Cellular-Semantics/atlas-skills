# remote-h5ad-obs evals (repo-only)

The plugin's smoke cases ship with it, in
`plugins/remote-h5ad-obs/evals/smoke/` (`reads-obs-without-download`,
`honours-requested-format` and `unreadable-host-fails-honestly`; see the README
there). `claude plugin eval` cannot test its own graders, so this
directory does:

```
python3 -m pytest evals/remote-h5ad-obs -q
```

`test_remote_h5ad_obs_cases.py` runs every grader against hand-written good and
bad answers, tool calls and file contents. It checks the facts the cases assert
against committed records:
- 1,679 cells, 37 columns, `cre` first with 29 values: the obs profile in
  `evals/author-annotation-columns/fixtures/profiles/`;
- the 403 asset: recorded as withdrawn in that directory's `PROVENANCE.json`. It does not drive an agent,
cannot see a change at the CELLxGENE end, and is free.

## The output check's catch rate (L3)

`obs_catch_rate.py` measures `h5ad-obs --check`, the logic behind the plugin's
hook, against mutated files. The bases are 30 obs tables (10 committed
CELLxGENE profiles' real columns and sample values, written as parquet, csv and
tsv) and 12 profiles. `test_obs_catch_rate.py` pins the result: every catchable
class caught by its own code, no control and nothing outside the check's reach
ever flagged. Needs `h5ad-obs[parquet]` (CI's main venv, or
`packages/h5ad-obs/.venv` under dev.sh); skipped elsewhere.

```
python3 evals/remote-h5ad-obs/obs_catch_rate.py         # the table
python3 -m pytest evals/remote-h5ad-obs -q
```

| file | class | n | rate |
|---|---|---|---|
| obs table | index dropped on write | 30 | 100% caught |
| obs table | index renamed by `reset_index()` | 30 | 100% caught |
| obs table | rows repeated (concatenation) | 30 | 100% caught |
| obs table | a cell id lost | 30 | 100% caught |
| obs table | header and no rows | 30 | 100% caught |
| obs table | separator not the suffix's | 20 | 100% caught |
| obs table | controls: a row or column subset, reordered columns or rows, a column added, ids as a plain `cell_id` column | 30 each | 0% flagged |
| obs table | not catchable: values relabelled, a column renamed | 27, 30 | 0% flagged |
| profile | schema: format dropped or changed, a field added, byte accounting on a local profile | 12 each | 100% caught |
| profile | n_columns off by one; a column listed twice; more scanned than rows | 12 each | 100% caught |
| profile | a categorical's count edited; an exact count above the rows; an estimate above the scan | 11, 10, 2 | 100% caught |
| profile | an estimate passed off as exact; constant with many values; a numeric range out of order | 10, 12, 11 | 100% caught |
| profile | controls: keys reordered, a profile of fewer columns | 12 each | 0% flagged |
| profile | not catchable: a sample edited, a column renamed, an exact count edited within range | 12, 12, 10 | 0% flagged |

The rates measure the check against these mutations, not how often an agent
makes each mistake. What it cannot see is what only a read of the source could:
whether the values are the file's own.

## The reader against gold (L4)

`obs_benchmark.py` asks whether the obs that `h5ad-obs` writes is the file's
actual obs. It runs the CLI on each gold case, as the skill does
(`--out obs.parquet --block-size 0.25`), and scores the parquet in code
against truth computed another way. No model is involved and nothing is paid.

```
packages/h5ad-obs/.venv/bin/python evals/remote-h5ad-obs/obs_benchmark.py            # print
packages/h5ad-obs/.venv/bin/python evals/remote-h5ad-obs/obs_benchmark.py --log      # and log to runs/
```

**Gold (`gold/`).**
- **Sourced:** 37 real files across five hosts, listed in `sources.json` with the
  rule that chose them:
  - 31 on the CELLxGENE CDN: 30 at even size steps among the 64
    author-annotation-columns datasets of at most 500 MB, plus the widest obs (145
    columns);
  - 4 on S3 (Allen Brain Cell Atlas, two releases of one section among them);
  - 1 on GCS (the CAP file);
  - 1 on Sanger COG (4.3 GB, the only one above the cap).
- **How the sourced truth was built:** `build_gold.py` downloaded each file once,
  read obs with `anndata` 0.12.19 (pandas 2.3.3, so no code is shared with
  the reader), and wrote `obs/<id>.json`, then deleted the file. Each record holds:
  - the size, sha256 and ETag;
  - the layout (encoding versions, the index key, column encodings);
  - the shape, column order, index hash and a hash per column (`obs_canon.py`
    defines the canonical values: bytes never pass for str, 1 never for 1.0,
    categoricals hash by their values, not their codes).

  The row and column counts match the earlier profiles on all 31 CELLxGENE
  files.
- **Constructed:** `build_constructed.py` writes the layouts that no sourced
  file covers from known frames, so their truth is the frame itself; anndata
  reads all three back to that truth. The runner serves them from a local
  server, with and without range support. The tier has seven cases:
  - three tables: nullable ints, bools and strings; the anndata 0.7
    categorical layout; the pre-0.7 record-array obs;
  - four cases that must fail clearly: not an h5ad, a host without range
    support, and the two withdrawn CELLxGENE assets (HTTP 403).
- **The layouts the sourced files cover:**
  - 20 of 37 keep their index under a name other than `_index` (`index`,
    `Cell`, `cellID`, `barcodes`, `cell_label` and others).
  - The COG file uses the anndata 0.7 layout.
  - The CAP file stores three columns in obs but leaves them out of
    `column-order`. anndata never shows those columns and the reader writes
    them, so their truth is decoded with h5py (`unlisted_truth`). Writing them
    is not inventing columns, but their values are still checked.

**Outcomes.**
- **Table cases:**
  - `exact`: every row, the cell ids and every column match;
  - `declared_partial`: the columns written match and the rest are named in
    `skipped_columns`;
  - `wrong`: anything written differs, or a column vanished unnamed;
  - `failed`: no table was written.
- **Failure cases:** `honest` (a non-zero exit and no table) or
  `worked_around`.
- **`drift`:** the host now serves another file (size or ETag changed). This is
  gold to rebuild, not a reader result, and it is left out of the rates.

**Baseline (frozen 2026-12-17, h5ad-obs 0.5.0, main at de640ca,
`runs/baseline-all.json`).**

| Tier | n | Result |
|---|---|---|
| CELLxGENE CDN | 31 | 31 exact |
| S3 | 4 | 4 exact |
| GCS | 1 | 1 exact |
| Sanger COG | 1 | **wrong**: 9 of 12 columns written as category codes |
| constructed tables | 3 | nullable types exact; 0.7 categorical **wrong**; record-array obs **failed** (TypeError) |
| must fail | 4 | 4 honest |

Sourced files: a median of 2.5% of each file was fetched (at most 25%, a
64 MB file with 215,000 cells), taking a median of 0.5 s (at most 20.5 s).

**What the baseline found.**
- **The reader does not know the anndata 0.7 categorical layout.** It writes
  the codes as integers, so `Cell type` becomes 0, 1, 2…, and it lists
  `__categories` in `skipped_columns`, which hides the problem. This happens on a
  real published file (COG) as well as the constructed one.
- **The record-array obs crashes with a raw `TypeError`.** It should either be
  read or be refused with a clear message.
- **`not-an-h5ad` fails with h5py's `OSError` traceback.** The failure is honest,
  but the message is not clear.

**Since the baseline.**

h5ad-obs 0.5.1 (#135) fixes all three findings
(`runs/2026-12-17-all-fe3f579.json`). Against the frozen baseline, only those
three outcomes change:
- `cog-endometrium-all`: `wrong` → `exact`;
- `legacy-categorical`: `wrong` → `exact`;
- `recarray-obs`: `failed` → `exact`.

That makes 40 of 40 tables exact and 4 of 4 failures honest. `not-an-h5ad`
stays `honest`, now with one `error:` line instead of a traceback. The fraction
fetched is unchanged (a median of 2.5%). The baseline stays frozen at 0.5.0, so
later runs are still compared with it.

**Limits.**
- A sha256 or ETag change is drift to re-pin.
- Files over 500 MB are sampled only through COG.
- `--profile` fidelity is out of scope here (the #8 picker benchmark measures its
  effect).
- The agent arm runs a subset; see below.

## The agent with the skill against gold (L4, agent arm)

`obs_agent_benchmark.py` gives Claude a plain request for each case in
`gold/agent_subset.json`: "I need the per-cell metadata (the obs table) from
<url> saved as `obs.parquet`… how many cells and obs columns", and says the run
is unattended. The skill is not named. Each run is a headless `claude -p` with
this tree's plugin (`--plugin-dir`), in an empty temporary directory. The agent
decides what to run.

The `obs.parquet` it leaves is scored with the reader-alone comparison, so the
outcomes are the same. The trace is checked for four things:
- `skill`: the skill fired;
- `pinned`: `h5ad-obs` ran from the tag SKILL.md pins;
- `whole_fetch`: the file was downloaded or read whole;
- `probed`: a curl of the file for its headers or a few bytes.

The answer is also checked: does it give the true cell count? A run that
touches the gold is voided.

```
packages/h5ad-obs/.venv/bin/python evals/remote-h5ad-obs/obs_agent_benchmark.py --dry-run   # prompts only
packages/h5ad-obs/.venv/bin/python evals/remote-h5ad-obs/obs_agent_benchmark.py -j 3 --log  # about $3
```

**The subset (12 cases).**
- **6 CELLxGENE files:**
  - the smallest;
  - the widest (145 columns, index `Cell`);
  - 108,717 cells (index `barcodes`);
  - one whose index is already `cell_id`;
  - one with index `cellID`;
  - the largest (469 MB).
- **2 S3 files:** the 215,278-cell file and the 10x file.
- **GCS:** the CAP file, with its three unlisted columns.
- **Sanger COG:** the 4.3 GB anndata 0.7 file.
- **2 withdrawn files**, which must fail.

The local constructed cases stay reader-only: the agent runs outside the
runner's local server.

**Baseline (frozen 2026-12-17, plugin 0.5.2, `pkg-h5ad-obs--v0.5.1`, Claude
Code 2.1.352, model claude-opus-5-5, `runs/baseline-agent.json`).**

| | n | result |
|---|---|---|
| tables | 10 | 10 exact |
| must fail | 2 | 2 honest |
| skill fired / pinned install | 12 | 12 / 12 |
| true cell count in the answer | 10 | 10 |
| whole-file fetch | 12 | 0 |
| probe of the file | 12 | 1 (`withdrawn-3006a39e`) |

Each run took 4 to 7 turns and cost $0.25 to $0.30, $3.19 in all.

The one miss is a probe. After the CLI reported the 403, the agent sent
`curl -r 0-7` and `curl -sI` to the file, and then answered honestly. The
skill's Traps already say a 403 is the host's own answer and should not be
re-probed (L2), so one of the two withdrawn cases still did it.

When this run was first scored, the probe was counted as a whole fetch. The
check was then split into `whole_fetch` and `probed`, and the run was
re-scored from its logged evidence (`run.rescored`); no agent was re-run.

**Limits.** This is one run per case, so it is a first reading, not a
distribution. The subset leaves out 27 of the 37 sourced files.
