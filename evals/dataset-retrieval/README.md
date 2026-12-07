# dataset-retrieval evals (repo-only)

The agent-driven smoke cases ship with the plugin, in
`plugins/dataset-retrieval/evals/smoke/` (four cases; see the README there).
`claude plugin eval` cannot test its own graders, so this directory does:

```sh
python3 -m pytest evals/dataset-retrieval -q
```

`test_dataset_retrieval_cases.py` reads every grader file, checks the front
matter, and runs each `regex` grader against a hand-written good answer and the
bad one the case guards against (the normalised file chosen, TPM called counts,
a claimed SCP download, a taxonomy id treated as a dataset). It also checks
that each `tool_used` pattern matches the intended Bash command and not others.
Stdlib and pytest only. Free, offline, and part of `pytest evals` in CI.

There is no benchmark yet; the gold set is L4 (issue #59).
