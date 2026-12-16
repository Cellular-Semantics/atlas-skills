# remote-h5ad-obs evals (repo-only)

The plugin's smoke case ships with it, in
`plugins/remote-h5ad-obs/evals/smoke/` (one case: `reads-obs-without-download`;
see the README there). `claude plugin eval` cannot test its own graders, so this
directory does:

```
python3 -m pytest evals/remote-h5ad-obs -q
```

`test_remote_h5ad_obs_cases.py` runs every grader against hand-written good and
bad answers and tool calls, and checks the facts the case asserts (1,679 cells,
37 columns, `cre` with 29 values) against the committed obs profile in
`evals/author-annotation-columns/fixtures/profiles/`. It does not drive an agent,
cannot see a change at the CELLxGENE end, and is free.

There is no accuracy benchmark or gold data for this plugin: it reads a file.
