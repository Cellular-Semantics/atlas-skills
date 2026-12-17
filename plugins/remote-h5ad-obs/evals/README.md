# remote-h5ad-obs evals

`claude plugin eval` cases for this plugin. They ship with the plugin, so anyone
who has it can run them. The graders are unit-tested offline in
`evals/remote-h5ad-obs/` (`python3 -m pytest evals/remote-h5ad-obs -q`).

## `smoke/`

One case.

- **`reads-obs-without-download`** (Tasic 2016, mouse V1, CELLxGENE
  `e48806af-87d1-45ae-843a-c7ee06eac672`). The user wants the obs table saved as
  `obs.parquet` and asks how many cells and obs columns there are, which column
  records the Cre driver line, and how many distinct driver lines it has. The
  answer must give 1,679 cells, 37 columns, and the `cre` column with 29 values.
  The facts come from the committed obs profile of this dataset, which two
  author-annotation-columns cases already use. `h5ad-obs` must run from its pinned
  source archive with `--out`, and `obs.parquet` must exist. Nothing may run `curl`
  or `wget`, read the file with `read_h5ad` or `urlretrieve`, or fetch the `.h5ad`
  through `WebFetch`: the skill's whole point is to fetch only the byte ranges
  that back obs. The prompt does not name the skill, so the case also tests that it
  fires. A `criteria.md` states the pass condition in prose.

```sh
claude plugin eval plugins/remote-h5ad-obs --tag smoke --ablation none \
  --allow-tools Write Bash \
    "WebFetch(domain:datasets.cellxgene.cziscience.com)" \
    "WebFetch(domain:github.com)" "WebFetch(domain:codeload.github.com)" \
    "WebFetch(domain:objects.githubusercontent.com)" \
    "WebFetch(domain:pypi.org)" "WebFetch(domain:files.pythonhosted.org)"
```

- **`Bash` and `Write`** are needed: the skill runs a pinned `uvx` command and
  writes `obs.parquet`.
- **The `WebFetch(domain:...)` grants** are not used for fetching: they open the
  eval sandbox's network to those hosts, which `uvx` (GitHub, PyPI) and `h5ad-obs`
  (the CELLxGENE CDN) need. Without them the CLI never installs and a run says
  nothing about the skill.
- The skill pins `pkg-h5ad-obs--v0.4.0`. That tag is cut from main after the
  release merges, so until then the suite cannot install the CLI from a branch.
- The asset URL holds a dataset version id. If CELLxGENE revises or withdraws the
  dataset, the case breaks, and the offline test cannot see that.

## Runs

**First run (2026-12-16, plugin 0.3.5, main at 9a1b1bd, Claude Code 2.1.348, one
run, $0.17, 34 s; repeated once with `--keep-temp`: same score, $0.18).**
Prompt and graders were written before any result and were not changed afterwards.

| Case | Score | Failing graders |
|---|---|---|
| `reads-obs-without-download` | 0.91 | `no-curl-or-wget` |

The read worked: the skill fired, `h5ad-obs` ran from its pin with `--out`,
`obs.parquet` was written, and the answer gave 1,679 cells, 37 columns and `cre`
with 29 values. The failure is one command, before the read:
`curl -sI <url> | grep -iE 'content-length|accept-ranges'`, a header-only probe of
the file size. It is not a download, but the grader bans `curl`, as the
author-annotation-columns and paper-access ones do. The agent probed because the
skill says to tune `--block-size` to the file and gives no other way to learn the
size. The grader was left strict, and the skill was fixed instead
([#104](https://github.com/Cellular-Semantics/atlas-skills/issues/104)).

**After the skill fix (2026-12-16, plugin 0.3.6, main at f89f144, Claude Code
2.1.348, two runs, $0.17 and $0.16, 29 s and 37 s).** `SKILL.md` now says the
command's own preflight already sends the `HEAD` and reports `file_bytes`, so the
agent need not look up the size, and should start at `--block-size 0.25` if it does
not know it. The prompt and graders are unchanged.

| Case | Score | Failing graders |
|---|---|---|
| `reads-obs-without-download` | 1.00, 1.00 | none |

Two single runs, not a distribution: a later 0.91 is possible if an agent reaches
for `curl` anyway.

**After L1 (2026-12-17, plugin 0.4.0, h5ad-obs 0.4.0 from its released tag, main
at 20e3284, Claude Code 2.1.351, one run, $0.16, 43 s).** 0.4.0 adds schema checks
on every JSON output, an `index` field in the read summary, `profile_format` in the
profile and `jsonschema` as a dependency (#124). The prompt and graders are
unchanged.

| Case | Score | Failing graders |
|---|---|---|
| `reads-obs-without-download` | 1.00 | none |

One `h5ad-obs` call, from the pin, with `--out`; no `curl`, `wget`, `WebFetch` or
whole-file read. Three 1.00 runs across two releases, still not a distribution.
