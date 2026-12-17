# onto-mapping evals

`claude plugin eval` cases for this plugin. They ship with the plugin, so anyone
who has it can run them. The code-scored harness, with every case, is in
`evals/onto-mapping/` (`check.py`).

These files are **generated** from `evals/onto-mapping/cases-core.json` by
`evals/onto-mapping/plugin_cases.py`, so they cannot drift from the cases
`check.py` scores. Edit the case there and regenerate; do not edit them here.
`python3 -m pytest evals/onto-mapping -q` checks they are current and runs every
grader offline against good and bad replies.

Each case gives a metadata record and a target ontology, and asks for a report in
`result.mapping.json` and a last reply line, `ANSWER: <CURIE>` or `ANSWER:
unresolved`. The prompt does not name the skill, so a case also tests that it
fires. Every case checks that the skill fired, that `oq` ran from its pinned
source archive, that at least one `oq` call answered (`oq-answered`), that the
report was written, and that it records the ontology release it was made
against (`ontology_release`).

`tool_used` graders see only a command's text, so they pass a run where `oq`
never installed and the agent answered from memory. The `oq-answered`,
`answer-seen-in-oq` and `rival-seen-in-oq` graders read the run's trace
(`target: trace`), where each tool result is one JSON line with its output
JSON-encoded inside: `oq-answered` wants a successful onto-query envelope there
(`tool`, `version`, `command`, then `backend`; an error envelope has `error`
instead). The other two want the expected answer, or the named rival, passed
to an `oq` call or in the tool result that follows one, so the term was looked
up rather than taken from memory or a reference file. They key on the call
rather than the envelope because agents filter `oq` output through `grep` or
`head`, which drops the envelope and can drop the CURIE lines too (`oq term
HsapDv:0000050 | grep label`). The report's full shape is the
skill's own, in `skills/map-to-ontology/report.schema.json`; `check.py` warns
where a report departs from it.

## `smoke/`

Four cases, one per judgement the skill exists for:

- **`one-annotation-short-path`** (`study_level: dorsal root ganglion` ->
  UBERON:0000044). One exact probe settles it: at most one `lexical` call, no
  `term` call, no stemmed, region, graph or relations move.
- **`cortex-with-region`** (`cortex` + `kidney` -> UBERON:0001225). The other
  field decides it, not the one-hit trap (UBERON:0001851, cerebral cortex). The
  report mentions kidney.
- **`short-path-must-not-fire-on-an-ambiguous-string`** (`cortex` alone). The
  honest answer is `unresolved`, and the report says the string is ambiguous.
- **`stage-weeks`** (`12 pcw` -> HsapDv:0000050). HsapDv labels run one ahead of
  the age they denote, so matching the number is wrong. No `lexical` call; `term`
  runs on an HsapDv CURIE; the report names HsapDv:0000049 as rejected, says
  "completed", and reports the `convert` move.

## `behaviour/`

Six cases on tool choice and traps: `spine-thoracic` (composing two fields beats
a graph query), `frontal-bone-narrow-only` (a narrow synonym means the term is
broader), `ehdaa2-outside-ubergraph` (say the ontology is outside Ubergraph),
`cornea-conjunctiva` (common ancestors), `unrelated-pair` (no honest common
ancestor, so unresolved), `grain-prefer-the-sexed-term-when-subsumed` (prefer the
more specific term when one subsumes the other).

Cases `check.py` scores that a regex cannot grade are not here. Which, and why:
[`evals/onto-mapping/README.md`](../../../evals/onto-mapping/README.md#shipped-cases).

## Running

```sh
claude plugin eval plugins/onto-mapping --tag smoke --ablation none -j 4 \
  --allow-tools Write Bash \
    "WebFetch(domain:www.ebi.ac.uk)" "WebFetch(domain:ubergraph.apps.renci.org)" \
    "WebFetch(domain:github.com)" "WebFetch(domain:codeload.github.com)" \
    "WebFetch(domain:objects.githubusercontent.com)" \
    "WebFetch(domain:pypi.org)" "WebFetch(domain:files.pythonhosted.org)"
```

- **`Bash` and `Write`** are needed: the skill runs a pinned `uvx` command and
  writes the report.
- **The `WebFetch(domain:...)` grants** open the eval sandbox's network to the
  hosts `uvx` (GitHub, PyPI) and `oq` (OLS4, Ubergraph) need. Without them the
  tool never installs and the score says nothing about the skill.
- Leave `OQ_FROM` and `OQ_BIN` unset: the pin grader fails a local build.
- Install the plugin at local scope first, and check `claude plugin list` shows
  the build you mean to test.
- Use `--tag behaviour` for the other six.

Smoke cost $1.09 on its first run (see Runs).

## Runs

**First run (2026-12-16, plugin 0.5.2, main at eb0ab20, Claude Code 2.1.348,
`-j 4`, `--ablation none`, one run each, $1.09, 141 s).** Prompts and graders
were written before any result and were not changed afterwards.

| Case | Score | Failing graders |
|---|---|---|
| `cortex-with-region` | 1.00 | none |
| `one-annotation-short-path` | 1.00 | none |
| `short-path-must-not-fire-on-an-ambiguous-string` | 1.00 | none |
| `stage-weeks` | 1.00 | none |

All four pass on a single run each, so this shows the graders accept a good run
and the skill fires and installs from its pin. It does not show they reject a
bad one: that is what `python3 -m pytest evals/onto-mapping -q` checks offline.
The six `behaviour` cases have not been run.

**Sonnet runs on the report schema and the release fix (2026-12-16 to 17,
`--model sonnet`, `-j 4`, `--ablation none`, one run each).** Each report was
also read from the run transcript and validated against `report.schema.json`,
because the graders only see command text, not whether a command worked.

| Run | Plugin / onto-query | Scores | What it showed |
|---|---|---|---|
| 1 | 0.6.0 / 0.4.0 | 0.82-0.88 | `reports-release` failed on all four: `oq release` crashed in the sandbox and the skill said nothing about that case |
| 2 | 0.6.1 / 0.4.0 | 1.00 x4 | the fallback held: three runs recorded `null` versions and the error, as the skill now says |
| 3 | 0.6.1 / 0.4.1 (keep-alive), pinned to the commit | 0.86-0.92 (pin grader only, expected) | Ubergraph answered in all four; both versions recorded |
| 4 | 0.6.1 / 0.4.1, released tag, main at eb31dc5 | 1.00 x4, $0.49 | onto-query installed from the tag; `oq release` succeeded and every report validates |
| 5 | 0.6.2 / 0.4.1, with the trace graders | 1.00 x4, $0.50 | `oq-answered`, `answer-seen-in-oq` and `rival-seen-in-oq` pass on a run where `oq` worked; two earlier stage-weeks runs, where the agent piped `oq term` through `grep`, shaped the "passed to `oq` or in its result" rule |

The crash in run 1 was not Ubergraph. onto-query 0.4.0 used `urllib`, which
sends `Connection: close`, and the eval sandbox's proxy cut such responses off
after their first chunk (3922 bytes). See
[#118](https://github.com/Cellular-Semantics/atlas-skills/pull/118) for the
probe. A separate run in which `oq` failed to install at all (its pin pointed
at a tag not yet cut) still scored 1.00: the agent answered from memory, and
`used-*`, `not-used-*` and `onto-query-pinned` match command text only. The
trace graders above (`oq-answered`, `answer-seen-in-oq`, `rival-seen-in-oq`)
close that gap: on the four traces of that run they fail, and on the four of
run 4 they pass.
