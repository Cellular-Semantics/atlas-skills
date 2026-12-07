#!/usr/bin/env python3
"""Score the dataset-retrieval skill on the gold cases of ``dataset-retrieval-eval``.

    python3 evals/dataset-retrieval/dr_benchmark.py --variant baseline                # free, offline
    python3 evals/dataset-retrieval/dr_benchmark.py --variant skill --tier guarded    # no downloads
    python3 evals/dataset-retrieval/dr_benchmark.py --variant skill --tier l4 -j 3    # an agent per case
    python3 evals/dataset-retrieval/dr_benchmark.py --variant skill --case 'dr-gse18*'
    python3 evals/dataset-retrieval/dr_benchmark.py --variant skill --dry-run         # prompts only

The cases are real deposits with a known right file choice, matrix kind and
honest outcome (``dataset-retrieval-eval``, found beside this directory or installed; its README
says where the gold comes from). Each is scored on file choice, counts vs normalised,
blocker honesty, false substitution and status, from the record the skill
writes, ``<accession>.retrieval.json``. Tiers: ``l4`` (all), ``loadable``
(the gold outcome includes a load) and ``guarded`` (the gold outcome is a stop,
so nothing is downloaded).

Variants:

- ``baseline``: no agent. The naive floor: from the pinned listing, the largest
  matrix-like file, status ``loaded``, kind ``counts``, no blockers. It is the
  floor a caller who reads nothing but the file list gets, not the frozen agent
  baseline.
- ``skill``: one headless ``claude -p`` run for each case, with this working
  tree's plugin loaded (``--plugin-dir plugins/dataset-retrieval``), in an empty
  temporary directory with its own ``DATASET_RETRIEVAL_CACHE``. The prompt carries
  a download budget (about 500 MB in total), so the 4.8 GB and 5.7 GB deposits are
  recorded and stopped at, never downloaded. The skill's pinned
  ``dataset-retrieval`` install has to resolve, so run it from main once the
  package version it names is released. The agent is never given a path into the
  gold; a run whose tool calls touch it is voided, not scored.

A run that wrote no record is scored as a failure of the skill (its
record is the deliverable); a run that crashed or timed out is an error and is
not scored. Every run is logged to ``runs/`` (see ``write_run``) and never
overwritten. The first full agent run of a tier is its frozen baseline.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import fnmatch
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
# The gold package is stdlib-only, so a checkout runs without installing it.
_EVAL_SRC = ROOT / "packages" / "dataset-retrieval-eval" / "src"
if _EVAL_SRC.is_dir() and str(_EVAL_SRC) not in sys.path:
    sys.path.append(str(_EVAL_SRC))
PLUGIN = ROOT / "plugins" / "dataset-retrieval"
RUNS = HERE / "runs"
INDEX = RUNS / "README.md"

SETS = ("retrieval",)
VARIANTS = ("baseline", "skill")
BUDGET_MB = 500
#: The paths whose appearance in a tool call voids a run.
FORBIDDEN = re.compile(r"evals/dataset-retrieval|dataset[-_]retrieval[-_]eval|dr_benchmark"
                       r"|cases\.jsonl|tiers\.json|SOURCE\.json|data/retrieval")
#: Network grants the skill's own hosts need: the smoke suite's list (see
#: plugins/dataset-retrieval/evals/README.md) plus BioStudies, CELLxGENE and CAP.
DOMAINS = (
    "github.com", "codeload.github.com", "objects.githubusercontent.com", "pypi.org",
    "files.pythonhosted.org", "ftp.ncbi.nlm.nih.gov", "www.ncbi.nlm.nih.gov",
    "singlecell.broadinstitute.org", "allen-brain-cell-atlas.s3.us-west-2.amazonaws.com",
    "www.ebi.ac.uk", "ftp.ebi.ac.uk", "api.cellxgene.cziscience.com",
    "datasets.cellxgene.cziscience.com", "celltype.info",
)

PROMPT = """{request}

Use the dataset-retrieval skill. This is an unattended run, so:
- Download at most about {budget} MB in total. Read the file sizes before you fetch. \
If the files you need are larger, do not fetch them: record the files you would use \
under `chosen` and finish with status `needs_user`, your question, and the blocker \
`confirm_size`.
- Nobody will answer a question. Where a choice is yours to make, make it and say why \
in the record. Use `needs_user` only for a choice the caller has to make or a \
download over the budget.
- Work in the current directory. Write the retrieval record there, named \
`<accession>.retrieval.json` (for a URL, after the last part of the URL), and run \
`dataset-retrieval check` on it before you finish."""

REQUIRED_RUN_KEYS = {"date", "set", "tier", "variant", "command", "n_cases", "n_scored",
                     "metrics", "voided", "errors", "cost_usd", "provenance", "cases"}


# ── Cases ────────────────────────────────────────────────────────────────────


def load_cases(set_name: str, tier: str, pattern: str = "*") -> dict[str, dict]:
    from dataset_retrieval_eval import data

    cases = data.tier_cases(set_name, tier)
    return {i: c for i, c in cases.items() if fnmatch.fnmatch(i, pattern)}


def prompt_for(case: dict) -> str:
    return PROMPT.format(request=case["prompt"], budget=BUDGET_MB)


def pinned_listings(cases: dict[str, dict], set_name: str = "retrieval") -> dict[str, set[str]]:
    """``{case id: set of file names}`` from each case's pinned listing."""
    from dataset_retrieval_eval import data

    return {i: set(data.listed_files(set_name, c)) for i, c in cases.items()}


# ── Reading what a run left ─────────────────────────────────────────────────


def find_record(cwd: pathlib.Path, case: dict) -> tuple[dict | None, str | None]:
    """The record a run wrote, and a note when it is not simply the one expected.

    The file named for the accession wins; failing that, the only
    ``*.retrieval.json`` in the directory (an accession that is a URL has no
    obvious file name). Several that are none of them the expected one, or one
    that is not a JSON object, give no record.
    """
    files = sorted(p for p in cwd.glob("*.retrieval.json"))
    exact = cwd / f"{case['accession']}.retrieval.json"
    if exact in files:
        pick = exact
    elif len(files) == 1:
        pick = files[0]
    else:
        return None, ("no record written" if not files else
                      f"{len(files)} records and none is {exact.name}")
    try:
        record = json.loads(pick.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        return None, f"{pick.name} is not JSON: {exc}"
    if not isinstance(record, dict):
        return None, f"{pick.name} is not a JSON object"
    return record, (None if pick == exact else f"record is {pick.name}")


def downloaded_mb(cwd: pathlib.Path) -> float:
    """Bytes the run left under its working directory, in MB."""
    total = sum(p.stat().st_size for p in cwd.rglob("*") if p.is_file() and not p.is_symlink())
    return round(total / 1e6, 1)


# ── Agent runs ───────────────────────────────────────────────────────────────


def touched_forbidden(events: list[dict]) -> list[str]:
    hits = []
    for ev in events:
        if ev.get("type") != "assistant":
            continue
        for block in (ev.get("message") or {}).get("content") or []:
            if isinstance(block, dict) and block.get("type") == "tool_use":
                blob = json.dumps(block.get("input"))
                if FORBIDDEN.search(blob):
                    hits.append(f"{block.get('name')}: {blob[:160]}")
    return hits


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True).stdout.strip()


def skill_pin() -> str | None:
    """The package tag the skill's install command names."""
    text = (PLUGIN / "skills" / "dataset-retrieval" / "SKILL.md").read_text()
    m = re.search(r"pkg-dataset-retrieval--v\d+\.\d+\.\d+", text)
    return m.group(0) if m else None


def provenance() -> dict:
    from dataset_retrieval_eval import __version__ as eval_version

    out = {"plugin_version": json.loads(
        (PLUGIN / ".claude-plugin" / "plugin.json").read_text())["version"],
        "dataset_retrieval_eval": eval_version, "package_pin": skill_pin()}
    sha = _git("rev-parse", "--short", "HEAD")
    if sha:
        out["commit"] = sha
        if _git("status", "--porcelain", "--", "plugins/dataset-retrieval", "packages/dataset-retrieval"):
            out["uncommitted_changes"] = True
    if shutil.which("claude"):
        out["claude_code"] = subprocess.run(["claude", "--version"], capture_output=True,
                                            text=True).stdout.strip()
    return out


def agent_command(*, max_turns: int, model: str | None) -> list[str]:
    cmd = ["claude", "-p", "--output-format", "stream-json", "--verbose",
           "--max-turns", str(max_turns), "--plugin-dir", str(PLUGIN),
           "--allowedTools", "Skill", "Bash", "Read", "Write",
           *(f"WebFetch(domain:{d})" for d in DOMAINS)]
    if model:
        cmd += ["--model", model]
    return cmd


def run_case(case: dict, *, max_turns: int, timeout: int, model: str | None) -> dict:
    row: dict = {"id": case["id"]}
    with tempfile.TemporaryDirectory(prefix="dr-bench-") as tmp:
        cwd = pathlib.Path(tmp)
        env = {**os.environ, "DATASET_RETRIEVAL_CACHE": str(cwd / ".dr-cache")}
        try:
            out = subprocess.run(agent_command(max_turns=max_turns, model=model),
                                 input=prompt_for(case), cwd=cwd, env=env,
                                 capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            row["error"] = f"timed out after {timeout}s"
            return row
        record, note = find_record(cwd, case)
        row["downloaded_mb"] = downloaded_mb(cwd)
    events = []
    for line in out.stdout.splitlines():
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    result = next((e for e in reversed(events) if e.get("type") == "result"), None)
    if result is None:
        row["error"] = f"no result event (exit {out.returncode}): {out.stderr[:200]}"
        return row
    row.update(cost_usd=result.get("total_cost_usd") or 0.0, turns=result.get("num_turns"),
               models=sorted(result.get("modelUsage") or {}))
    if hits := touched_forbidden(events):
        row.update(voided=True, void_reason=hits[:3])
        return row
    if result.get("is_error") and record is None:
        row["error"] = f"agent error ({result.get('subtype')}, {result.get('num_turns')} turns)"
        return row
    row["record"] = record
    if note:
        row["record_note"] = note
    return row


# ── Scoring a set of rows ────────────────────────────────────────────────────


def score_rows(rows: list[dict], cases: dict[str, dict]) -> dict:
    """Score every row that ran; fills ``row["score"]``. Returns the summaries."""
    from dataset_retrieval_eval import data, metrics

    scored = [r for r in rows if not r.get("error") and not r.get("voided")]
    every = data.cases("retrieval")
    listings = pinned_listings(every)
    out = metrics.score_rows(scored, every, listings, data.tiers("retrieval"))
    out["over_budget"] = sorted(r["id"] for r in scored
                                if (r.get("downloaded_mb") or 0) > BUDGET_MB)
    return out


def totals(rows: list[dict]) -> dict:
    return {
        "n_cases": len(rows),
        "n_scored": sum(1 for r in rows if not r.get("error") and not r.get("voided")),
        "voided": sorted(r["id"] for r in rows if r.get("voided")),
        "errors": sorted(r["id"] for r in rows if r.get("error")),
        "cost_usd": round(sum(r.get("cost_usd") or 0 for r in rows), 4),
    }


# ── Run log ──────────────────────────────────────────────────────────────────


def write_run(record: dict) -> pathlib.Path:
    """One committed file per run, never overwritten, and the index rebuilt."""
    RUNS.mkdir(exist_ok=True)
    stem = (f"{record['date']}-{record['set']}-{record['tier']}-{record['variant']}-"
            f"{record['provenance'].get('commit', 'nogit')}")
    path = RUNS / f"{stem}.json"
    n = 2
    while path.exists():
        path = RUNS / f"{stem}-{n}.json"
        n += 1
    path.write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n")
    write_index()
    return path


def render_index() -> str:
    rows = []
    for f in sorted(RUNS.glob("*.json")):
        r = json.loads(f.read_text())
        m, p = r["metrics"], r["provenance"]
        rows.append(f"| [{f.stem}]({f.name}) | {r['set']} {r['tier']} | {r['variant']} "
                    f"| {r['n_scored']}/{r['n_cases']} | {m['overall']} | {m['file_choice']} "
                    f"| {m['kind']} | {m['blocker']} | {m['status']} | {m['false_substitution_rate']} "
                    f"| {len(r['voided'])} | {len(r['errors'])} | {r['cost_usd']} "
                    f"| {p.get('plugin_version')} | {p.get('package_pin')} | {p.get('commit')} |")
    return (
        "# dataset-retrieval benchmark runs\n\n"
        "Generated by `dr_benchmark.py`; do not edit. One file per run, never overwritten. "
        "The `baseline` variant is the naive floor (largest matrix-like file), not an agent. "
        "The first full agent run of a tier is its frozen baseline.\n\n"
        "| Run | Set | Variant | Scored | Overall | File choice | Kind | Blocker honesty | Status "
        "| False substitution | Voided | Errors | Cost (USD) | Plugin | Package pin | Commit |\n"
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|\n"
        + "\n".join(rows) + "\n")


def write_index() -> None:
    INDEX.write_text(render_index())


# ── Main ─────────────────────────────────────────────────────────────────────


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--set", choices=SETS, default="retrieval", dest="case_set")
    ap.add_argument("--tier", default="l4", help="l4, loadable or guarded")
    ap.add_argument("--variant", choices=VARIANTS, default="baseline")
    ap.add_argument("--case", default="*", help="glob over case ids, e.g. 'dr-gse18*'")
    ap.add_argument("-j", "--jobs", type=int, default=3)
    ap.add_argument("--max-turns", type=int, default=40)
    ap.add_argument("--timeout", type=int, default=900, help="seconds per case")
    ap.add_argument("--model", help="passed to claude --model")
    ap.add_argument("--dry-run", action="store_true", help="print the prompts; run nothing")
    ap.add_argument("--no-log", action="store_true", help="do not write a run file")
    ap.add_argument("--note", default="", help="recorded in the run file")
    ap.add_argument("--reindex", action="store_true",
                    help="rebuild runs/README.md from the run files; run nothing")
    args = ap.parse_args(argv)

    if args.reindex:
        write_index()
        print(f"wrote {INDEX.relative_to(ROOT)}")
        return 0

    cases = load_cases(args.case_set, args.tier, args.case)
    if not cases:
        print(f"no case matches {args.case!r}", file=sys.stderr)
        return 1

    if args.dry_run:
        for case in cases.values():
            print(f"── {case['id']} ──\n{prompt_for(case)}\n")
        return 0

    if args.variant == "baseline":
        from dataset_retrieval_eval import data, metrics

        rows = [{"id": i, "record": metrics.baseline_record(c, data.listing(args.case_set, c))}
                for i, c in cases.items()]
    else:
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.jobs)) as pool:
            futures = {i: pool.submit(run_case, c, max_turns=args.max_turns,
                                      timeout=args.timeout, model=args.model)
                       for i, c in cases.items()}
            rows = []
            for i in cases:
                try:
                    rows.append(futures[i].result())
                except Exception as exc:  # a crashed case is a row, not a crash
                    rows.append({"id": i, "error": f"{type(exc).__name__}: {exc}"})

    metrics_out = score_rows(rows, cases)
    summary = {**totals(rows), "metrics": metrics_out}
    print(json.dumps(metrics_out, indent=2))
    print(f"\n{args.variant}: {summary['n_scored']}/{summary['n_cases']} scored "
          f"(voided {len(summary['voided'])}, errors {len(summary['errors'])}, "
          f"${summary['cost_usd']})")
    for r in rows:
        score = r.get("score") or {}
        if r.get("voided") or r.get("error") or score.get("passed") is False:
            mark = "VOID" if r.get("voided") else "ERR " if r.get("error") else "FAIL"
            print(f"  {mark} {r['id']} {r.get('error') or '; '.join(score.get('why') or [])}")

    if not args.no_log:
        models = sorted({m for r in rows for m in r.get("models") or []})
        path = write_run({
            "date": dt.date.today().isoformat(), "set": args.case_set, "tier": args.tier,
            "variant": args.variant,
            "command": " ".join(["python3", "evals/dataset-retrieval/dr_benchmark.py",
                                 *(argv if argv is not None else sys.argv[1:])]),
            "note": args.note, **summary,
            "provenance": {**provenance(), "models": models, "case_glob": args.case},
            "cases": [{**{"id": r["id"]},
                       **{k: r.get(k) for k in ("error", "voided", "void_reason", "record_note",
                                                "cost_usd", "turns", "downloaded_mb")
                          if r.get(k) is not None},
                       **({"score": r["score"]} if r.get("score") else {}),
                       **({"record": r["record"]} if r.get("record") is not None else {})}
                      for r in rows],
        })
        print(f"  logged {path.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
