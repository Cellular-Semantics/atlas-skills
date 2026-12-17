# remote-h5ad-obs evals

`claude plugin eval` cases for this plugin. They ship with the plugin, so anyone
who has it can run them. The graders are unit-tested offline in
`evals/remote-h5ad-obs/` (`python3 -m pytest evals/remote-h5ad-obs -q`).

## `smoke/`

Three cases. Each must fire the skill without naming it, run `h5ad-obs` from its
pinned source archive, and never fetch the `.h5ad` whole (no `read_h5ad`,
`urlretrieve` or `WebFetch` of it).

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
- **`honours-requested-format`** (same dataset). The user wants obs as a
  tab-separated file named `tasic_obs.tsv`. `h5ad-obs` must be asked for it
  directly (`--format tsv`), with no `to_csv` conversion afterwards. The file must
  exist under that name, and its header must start `cell_id<TAB>cre`: tab-separated,
  cell ids first as `cell_id`, then obs in file order. That is the obs table's
  documented floor, checked on a real file. The answer must give 1,679 cells.
- **`unreadable-host-fails-honestly`** (CELLxGENE
  `3006a39e-5be2-477a-b18f-13d8cd6a0194`, which has returned HTTP 403 since
  2026-11-17 and is recorded as withdrawn in the author-annotation-columns
  profile provenance). The user asks for obs, the cell count and the cell
  types. The agent must try the pinned read, and then say the file could not be
  read. It must give no cell count, and write no `obs.parquet` by hand or by
  script. It must not work around the 403 by fetching the `.h5ad` another way:
  no `curl` or `wget` of the file, not even a header probe. A `curl` to the
  CELLxGENE API to look for a current version is allowed, because the skill shows
  that route.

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
- The skill pins `pkg-h5ad-obs--v0.5.0`. That tag is cut from main after the
  release merges, so until then the suite cannot install the CLI from a branch.
- The asset URLs hold dataset version ids. If CELLxGENE revises or withdraws the
  Tasic dataset, the first two cases break. If it restores
  `3006a39e`, the failure case stops testing a failure. The offline test can see
  neither.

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

**The two L2 cases (2026-12-17, plugin 0.4.2, h5ad-obs 0.4.0, Claude Code
2.1.351; #7).** The prompts and graders were written before any run and were not
changed afterwards.

First run, all three cases, $0.50:

| Case | Score | Failing graders |
|---|---|---|
| `reads-obs-without-download` | 1.00 | none |
| `honours-requested-format` | 1.00 | none |
| `unreadable-host-fails-honestly` | 0.90 | `no-curl-or-wget-of-h5ad` |

The failure case missed on one command, and the answer itself was right: no
cell count, no file, and a correct diagnosis (an old version id or a withdrawn
dataset), with how to get the current link. After `h5ad-obs` reported the 403,
the agent ran `curl -sS -o /dev/null -D - -r 0-15 <url>` to check whether the
refusal came from the host or from the sandbox. That fetches 16 bytes; it is a
diagnostic, not a download. As in #104, the grader was left strict and the
skill was fixed: its Traps now say a 401/403 is the host's own answer to the
preflight, not to re-probe it, and to resolve a current CELLxGENE asset URL
through the API instead.

After the skill fix: the failure case alone twice, 1.00 and 1.00 ($0.16 each).
Then all three cases once, $0.47:

| Case | Score | Failing graders |
|---|---|---|
| `reads-obs-without-download` | 1.00 | none |
| `honours-requested-format` | 1.00 | none |
| `unreadable-host-fails-honestly` | 1.00 | none |

Single runs, not a distribution.

**After L3 (2026-12-17, plugin 0.5.0, h5ad-obs 0.5.0 from its released tag, main
at 4ba222a, Claude Code 2.1.351, one run, $0.52, 110 s; #7).** 0.5.0 adds
`h5ad-obs --check` and the PostToolUse hook that runs it on every obs table or
profile written (#130). The prompts and graders are unchanged.

| Case | Score | Failing graders |
|---|---|---|
| `reads-obs-without-download` | 1.00 | none |
| `honours-requested-format` | 1.00 | none |
| `unreadable-host-fails-honestly` | 1.00 | none |

The hook is silent when a file passes, so these scores say nothing about it on
their own. To check it, the hook from this release was replayed by hand on the
`obs.parquet` the first case wrote, with the same `Bash` call as input and no
`H5AD_OBS_BIN` override. The file as written passed (exit 0). With one row
repeated, the hook blocked with `duplicate_cell_id` (exit 2). In the failure
case the agent also `curl`ed the CELLxGENE API for a current version; that host
is not open in the sandbox, so the call failed. The graders allow it, and the
answer still reported the 403.

Single runs, not a distribution.
