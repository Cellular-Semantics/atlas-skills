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

There is no accuracy benchmark or gold data for this plugin: it reads a file.
