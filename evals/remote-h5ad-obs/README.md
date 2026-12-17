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

There is no accuracy benchmark or gold data for this plugin: it reads a file.
