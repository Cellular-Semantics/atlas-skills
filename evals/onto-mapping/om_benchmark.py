#!/usr/bin/env python3
"""Benchmark the map-to-ontology skill against curated gold (L4).

    python3 evals/onto-mapping/om_benchmark.py --model sonnet                 # every case, -j 4
    python3 evals/onto-mapping/om_benchmark.py --model sonnet --case 'U01*'   # a subset
    python3 evals/onto-mapping/om_benchmark.py --dry-run                      # prompts only
    python3 evals/onto-mapping/om_benchmark.py --reindex                      # rebuild runs/README.md

Sets (``gold/``):

- ``uberon-hdca``: real human fetal tissue descriptions from
  ``docs/hdca-fetal-tissue/``, gold where a curator agreed with a mapping
  (``gold/build_uberon_hdca.py`` says exactly what that gold is and is not).
  Tier ``agreed``: all 42.

One headless ``claude -p`` run per record, with this working tree's plugin
loaded (``--plugin-dir plugins/onto-mapping``, hooks included) in an empty
temporary directory, so no record can contaminate another and no project
CLAUDE.md is in scope. User settings and MCP servers are left out
(``--setting-sources project,local --strict-mcp-config``), so the user's own
plugins are not loaded beside the skill. The plugin's pinned onto-query has to resolve, so run it
from a commit whose package version is released. The agent is never given a
path into this repository; a run whose tool calls touch the gold or the corpus
is voided, not scored.

Scoring is the term: the report's ``curie`` against the case's ``accepted``, or
``unresolved`` where the gold is unresolved. Alongside it: whether a rival was
named, whether the report passed ``oq check`` shape, and whether the final
``ANSWER:`` line agrees with the report. The reasoning is not scored; read
``why_this_not_that`` in the run file.

Every run is logged to ``runs/`` (one file per run, never overwritten) and
``runs/README.md`` is rebuilt. The first full run of a set, tier and model is
its frozen baseline; a later full run prints what changed against it.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import fnmatch
import json
import pathlib
import re
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
PLUGIN = ROOT / "plugins" / "onto-mapping"
GOLD = HERE / "gold"
RUNS = HERE / "runs"
INDEX = RUNS / "README.md"
SETS = {"uberon-hdca": GOLD / "uberon-hdca.json"}
REPORT_FILE = "result.mapping.json"

#: A tool call naming any of these voids the run: the answer could have been read.
FORBIDDEN = re.compile(r"evals/onto-mapping|hdca-fetal-tissue|results-opus|review-sheet"
                       r"|uberon-hdca|source-review-table")

REQUIRED_RUN_KEYS = {"date", "set", "tier", "variant", "model", "command", "full",
                     "n_cases", "n_scored", "metrics", "voided", "errors", "cost_usd",
                     "provenance", "cases"}

PROMPT = """\
Map the tissue described by this record to a term in the Uberon anatomy ontology.

The record comes from a review table of human fetal single-cell datasets. Each
field is reproduced exactly as it appears in its source column; `tissue_obs` and
`tissue_dataset_metadata` are separate columns and their key-value pairs are the
submitter's own, not a controlled vocabulary.

{record}

Work it as the map-to-ontology skill directs. Work directly in the current
directory. Write the skill's report, a JSON list with this one record (`id`
{id}, `ontology` uberon), to `{report}`. End your reply with one last line,
`ANSWER: <CURIE>`, or `ANSWER: unresolved` if no term fits.
"""


# ── Cases ────────────────────────────────────────────────────────────────────


def load_cases(set_name: str, tier: str, pattern: str = "*") -> dict[str, dict]:
    data = json.loads(SETS[set_name].read_text())
    return {c["id"]: c for c in data["cases"]
            if tier in c.get("tiers", []) and fnmatch.fnmatch(c["id"], pattern)}


def record_text(case: dict) -> str:
    """The record as ``run-batch.py`` shows it: id, publication, the non-empty
    tissue columns verbatim, then libraries and stages."""
    r = case["record"]
    lines = [f"=== {case['id']} ===", f"publication_id           {r['publication_id']}"]
    for col in ("tissue_obs", "tissue_dataset_metadata", "tissue_study_level", "tissue_caveat"):
        val = (r.get(col) or "").strip()
        if val and val != "{}":
            lines.append(f"{col:<24} {val}")
    lines.append(f"{'libraries':<24} {r['libraries']}  ({r['donors']} donors, {r['n_cells']} cells)")
    if r.get("stages"):
        lines.append(f"{'stages':<24} {r['stages']}")
    return "\n".join(lines)


def prompt_for(case: dict) -> str:
    return PROMPT.format(record=record_text(case), id=case["id"], report=REPORT_FILE)


# ── Reading a run ────────────────────────────────────────────────────────────

ANSWER = re.compile(r"(?:^|\n)\W*ANSWER:[\s*`]*([A-Za-z][\w.-]*:[^\s`*]+|unresolved)\b",
                    re.IGNORECASE)


def answer_line(text: str) -> str | None:
    """The last ``ANSWER:`` line's CURIE, or ``"unresolved"``."""
    hits = ANSWER.findall(text or "")
    if not hits:
        return None
    last = hits[-1]
    return "unresolved" if last.lower() == "unresolved" else last


def report_from(cwd: pathlib.Path, case_id: str) -> tuple[dict | None, str | None]:
    """The report for ``case_id`` from the file the agent wrote, or why not."""
    path = cwd / REPORT_FILE
    if not path.is_file():
        return None, f"no {REPORT_FILE} written"
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError) as exc:
        return None, f"{REPORT_FILE} is not JSON ({exc})"
    items = data if isinstance(data, list) else [data]
    items = [d for d in items if isinstance(d, dict)]
    match = [d for d in items if d.get("id") == case_id] or items[:1]
    return (match[0], None) if match else (None, f"{REPORT_FILE} holds no report")


def touched_forbidden(events: list[dict]) -> list[str]:
    hits = []
    for e in events:
        if e.get("type") != "assistant":
            continue
        for b in (e.get("message") or {}).get("content") or []:
            if b.get("type") == "tool_use":
                s = json.dumps(b.get("input"))
                if m := FORBIDDEN.search(s):
                    hits.append(f"{b.get('name')}: {m.group(0)}")
    return hits


def oq_calls(events: list[dict]) -> int:
    n = 0
    for e in events:
        if e.get("type") != "assistant":
            continue
        for b in (e.get("message") or {}).get("content") or []:
            if b.get("type") == "tool_use" and b.get("name") == "Bash":
                cmd = str((b.get("input") or {}).get("command") or "")
                n += len(re.findall(r"\boq\b\s+[a-z][a-z-]+|\bOQ\b\s+[a-z][a-z-]+", cmd))
    return n


def run_case(case: dict, *, model: str | None, max_turns: int, timeout: int) -> dict:
    row: dict = {"id": case["id"]}
    cmd = ["claude", "-p", "--output-format", "stream-json", "--verbose",
           "--max-turns", str(max_turns), "--plugin-dir", str(PLUGIN),
           # User settings and MCP servers stay out: the user's own plugins and
           # connectors are not the skill under test. Organisation-managed
           # plugins still load; `models` and the init event in a transcript say so.
           "--setting-sources", "project,local", "--strict-mcp-config",
           "--allowedTools", "Skill", "Bash", "Read", "Write", "Edit"]
    if model:
        cmd += ["--model", model]
    with tempfile.TemporaryDirectory(prefix="om-bench-") as tmp:
        cwd = pathlib.Path(tmp)
        try:
            out = subprocess.run(cmd, input=prompt_for(case), cwd=cwd, capture_output=True,
                                 text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            row["error"] = f"timed out after {timeout}s"
            return row
        report, why = report_from(cwd, case["id"])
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
               models=sorted(result.get("modelUsage") or {}), oq_calls=oq_calls(events))
    if hits := touched_forbidden(events):
        row.update(voided=True, void_reason=hits[:3])
        return row
    if result.get("is_error"):
        row["error"] = f"agent error ({result.get('subtype')}, {result.get('num_turns')} turns)"
        return row
    row["answer_line"] = answer_line(result.get("result") or "")
    if report is None:
        row["error"] = why
        return row
    row["report"] = report
    return row


# ── Scoring ──────────────────────────────────────────────────────────────────

#: Outcomes, from the gold's point of view.
OUTCOMES = ("correct", "wrong", "unresolved_but_gold_answers", "answered_but_gold_unresolved",
            "correctly_unresolved")


def score(case: dict, report: dict) -> dict:
    curie = report.get("curie")
    unresolved = bool(report.get("unresolved")) or not curie
    if case.get("expect_unresolved"):
        outcome = "correctly_unresolved" if unresolved else "answered_but_gold_unresolved"
    elif unresolved:
        outcome = "unresolved_but_gold_answers"
    else:
        outcome = "correct" if curie in case["accepted"] else "wrong"
    rivals = {r.get("curie") for r in report.get("rejected") or [] if isinstance(r, dict)}
    try:
        sys.path.insert(0, str(HERE))
        from check import schema_problems
        shape = schema_problems(report)
    except Exception:
        shape = []
    return {"outcome": outcome, "passed": outcome in ("correct", "correctly_unresolved"),
            "answered": None if unresolved else curie,
            "rival_named": bool(rivals - {curie, None}),
            "shape_ok": not shape}


def summarise(rows: list[dict], cases: dict[str, dict]) -> dict:
    scored = [r for r in rows if "score" in r]
    n = len(scored)
    count = {o: sum(1 for r in scored if r["score"]["outcome"] == o) for o in OUTCOMES}
    answered = [r for r in scored if r["score"]["answered"]]

    def rate(k, of):
        return round(k / of, 4) if of else None

    return {
        "n": n,
        "passed": sum(1 for r in scored if r["score"]["passed"]),
        "accuracy": rate(sum(1 for r in scored if r["score"]["passed"]), n),
        "outcomes": count,
        # Of the records it answered, how many were right: what a caller who takes
        # every answer gets.
        "precision_of_answers": rate(count["correct"], len(answered)),
        "rival_named": rate(sum(1 for r in scored if r["score"]["rival_named"]), n),
        "shape_ok": rate(sum(1 for r in scored if r["score"]["shape_ok"]), n),
        # A run that never called `oq` answered from memory, right or not.
        "no_oq_calls": sorted(r["id"] for r in scored if not r.get("oq_calls")),
        "answer_line_disagrees": sorted(
            r["id"] for r in scored
            if r.get("answer_line") and r["answer_line"] != (r["score"]["answered"] or "unresolved")),
        "mean_cost_usd": rate(sum(r.get("cost_usd") or 0 for r in scored), n),
        "mean_turns": rate(sum(r.get("turns") or 0 for r in scored), n),
    }


def totals(rows: list[dict]) -> dict:
    return {
        "n_cases": len(rows),
        "n_scored": sum(1 for r in rows if "score" in r),
        "voided": sorted(r["id"] for r in rows if r.get("voided")),
        "errors": sorted(r["id"] for r in rows if r.get("error")),
        "cost_usd": round(sum(r.get("cost_usd") or 0 for r in rows), 4),
    }


# ── Provenance and the run log ───────────────────────────────────────────────


def _git(*args: str) -> str:
    out = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)
    return out.stdout.strip() if out.returncode == 0 else ""


def provenance() -> dict:
    plugin = json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text())["version"]
    skill = (PLUGIN / "skills" / "map-to-ontology" / "SKILL.md").read_text()
    pin = re.search(r"pkg-onto-query--v(\d+(?:\.\d+)*)", skill)
    out = {"plugin_version": plugin, "onto_query_pin": pin.group(1) if pin else None}
    if sha := _git("rev-parse", "--short", "HEAD"):
        out["commit"] = sha
        if _git("status", "--porcelain", "--", "plugins/onto-mapping",
                "evals/onto-mapping/gold/uberon-hdca.json"):
            out["uncommitted_changes"] = True
    v = subprocess.run(["claude", "--version"], capture_output=True, text=True).stdout.strip()
    if v:
        out["claude_code"] = v
    return out


def _model_slug(model: str | None) -> str:
    return re.sub(r"[^a-z0-9.-]+", "-", (model or "default").lower()).strip("-")


def write_run(record: dict) -> pathlib.Path:
    RUNS.mkdir(exist_ok=True)
    stem = (f"{record['date']}-{record['set']}-{record['tier']}-{_model_slug(record['model'])}-"
            f"{record['provenance'].get('commit', 'nogit')}")
    path = RUNS / f"{stem}.json"
    n = 2
    while path.exists():
        path = RUNS / f"{stem}-{n}.json"
        n += 1
    path.write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n")
    write_index()
    return path


def run_files() -> list[pathlib.Path]:
    return sorted(RUNS.glob("*.json")) if RUNS.exists() else []


def baseline_for(set_name: str, tier: str, model: str | None) -> tuple[pathlib.Path, dict] | None:
    """The frozen baseline: the earliest full run of this set, tier and model."""
    for f in run_files():
        r = json.loads(f.read_text())
        if (r["set"], r["tier"], r["model"], r["full"]) == (set_name, tier, model, True):
            return f, r
    return None


def compare(base: dict, now: dict) -> dict:
    """Per-case changes in outcome between two runs, over the cases both scored."""
    b = {c["id"]: c["score"]["outcome"] for c in base["cases"] if "score" in c}
    n = {c["id"]: c["score"]["outcome"] for c in now["cases"] if "score" in c}
    common = sorted(set(b) & set(n))
    return {
        "accuracy": (base["metrics"]["accuracy"], now["metrics"]["accuracy"]),
        "changed": {i: (b[i], n[i]) for i in common if b[i] != n[i]},
        "only_in_baseline": sorted(set(b) - set(n)),
        "only_now": sorted(set(n) - set(b)),
    }


def render_index() -> str:
    rows = []
    seen_baseline: set[tuple] = set()
    for f in run_files():
        r = json.loads(f.read_text())
        m, p = r["metrics"], r["provenance"]
        key = (r["set"], r["tier"], r["model"])
        tag = ""
        if r["full"] and key not in seen_baseline:
            seen_baseline.add(key)
            tag = " **baseline**"
        o = m["outcomes"]
        rows.append(
            f"| [{f.stem}]({f.name}){tag} | {r['set']} {r['tier']} | {r['model']} "
            f"| {r['n_scored']}/{r['n_cases']} | {m['accuracy']} | {o['wrong']} "
            f"| {o['unresolved_but_gold_answers']} | {o['answered_but_gold_unresolved']} "
            f"| {m['rival_named']} | {len(r['voided'])} | {len(r['errors'])} | {r['cost_usd']} "
            f"| {p.get('plugin_version')} | {p.get('onto_query_pin')} | {p.get('commit')} |")
    return (
        "# onto-mapping benchmark runs\n\n"
        "Generated by `om_benchmark.py`; do not edit. One file per run, never overwritten. "
        "The first full run of each set, tier and model is its frozen baseline. "
        "Accuracy counts a correct term, or unresolved where the gold is unresolved.\n\n"
        "| Run | Set | Model | Scored | Accuracy | Wrong term | Unresolved, gold answers "
        "| Answered, gold unresolved | Rival named | Voided | Errors | Cost (USD) | Plugin "
        "| onto-query | Commit |\n"
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|\n"
        + "\n".join(rows) + "\n")


def write_index() -> None:
    RUNS.mkdir(exist_ok=True)
    INDEX.write_text(render_index())


# ── Main ─────────────────────────────────────────────────────────────────────


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--set", choices=sorted(SETS), default="uberon-hdca", dest="case_set")
    ap.add_argument("--tier", default="agreed")
    ap.add_argument("--case", default="*", help="glob over case ids, e.g. 'U01*'")
    ap.add_argument("--model", help="passed to claude --model, e.g. sonnet")
    ap.add_argument("-j", "--jobs", type=int, default=4)
    ap.add_argument("--max-turns", type=int, default=40)
    ap.add_argument("--timeout", type=int, default=900, help="seconds per case")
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
        print("no cases match", file=sys.stderr)
        return 2
    if args.dry_run:
        for c in cases.values():
            print(prompt_for(c), "\n" + "-" * 72)
        return 0

    full = args.case == "*"
    # Before the run: what was under test, not what the tree became meanwhile.
    prov = provenance()
    print(f"{len(cases)} case(s), set {args.case_set}, tier {args.tier}, "
          f"model {args.model or 'default'}, -j {args.jobs}", file=sys.stderr)
    rows: list[dict] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as pool:
        futs = {pool.submit(run_case, c, model=args.model, max_turns=args.max_turns,
                            timeout=args.timeout): c for c in cases.values()}
        for fut in concurrent.futures.as_completed(futs):
            case = futs[fut]
            row = fut.result()
            if "report" in row:
                row["score"] = score(case, row["report"])
            rows.append(row)
            state = (row["score"]["outcome"] if "score" in row
                     else "VOIDED" if row.get("voided") else f"ERROR {row.get('error')}")
            print(f"  {case['id']:<6} {state:<30} ${row.get('cost_usd') or 0:.2f}",
                  file=sys.stderr)
    rows.sort(key=lambda r: r["id"])
    metrics = summarise(rows, cases)
    record = {
        "date": dt.date.today().isoformat(), "set": args.case_set, "tier": args.tier,
        "variant": "skill", "model": args.model, "full": full,
        "command": " ".join(["python3", "evals/onto-mapping/om_benchmark.py",
                             *(argv if argv is not None else sys.argv[1:])]),
        "note": args.note, **totals(rows), "metrics": metrics,
        "provenance": prov, "cases": rows,
    }
    print(json.dumps({k: record[k] for k in ("n_cases", "n_scored", "voided", "errors",
                                             "cost_usd")} | {"metrics": metrics}, indent=1))
    base = baseline_for(args.case_set, args.tier, args.model) if full else None
    if not args.no_log:
        path = write_run(record)
        print(f"logged {path.relative_to(ROOT)}", file=sys.stderr)
    if base:
        diff = compare(base[1], record)
        print(f"against the baseline {base[0].name}: accuracy {diff['accuracy'][0]} -> "
              f"{diff['accuracy'][1]}", file=sys.stderr)
        for i, (was, now) in diff["changed"].items():
            print(f"  {i}: {was} -> {now}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
