#!/usr/bin/env python3
"""Score the paper-access skill on two gold sets from the ``paper-access-eval`` package.

    python3 evals/paper-access/pa_benchmark.py --set resolution --variant baseline   # free, offline
    python3 evals/paper-access/pa_benchmark.py --set availability --variant baseline # free, live
    python3 evals/paper-access/pa_benchmark.py --set resolution --variant skill --tier l4
    python3 evals/paper-access/pa_benchmark.py --set availability --variant skill --case 'av-00*'
    python3 evals/paper-access/pa_benchmark.py --set resolution --dry-run            # prompts only

Sets (``paper-access-eval`` must be installed; see its README for what the gold is):

- ``resolution``: a rough citation, a gold PMID and DOI, or no paper at all.
- ``availability``: a paper with a known class of availability: article XML in
  Europe PMC, a free PDF elsewhere, or closed.

Variants:

- ``baseline``: no agent. For ``resolution``, the lookup's first candidate (the
  floor a caller who takes the top hit gets), read from the snapshot. For
  ``availability``, the waterfall alone (``paper_access.waterfall.fetch`` with the
  index probe off), run live into a temporary store; this needs ``paper-access``
  installed and network.
- ``skill``: one headless ``claude -p`` run for each case, with this working
  tree's plugin loaded (``--plugin-dir plugins/paper-access``), in an empty
  temporary directory. The skill's pinned ``paper-access`` install has to
  resolve, so run it from main once the package version it names is released.
  The agent is never given a path into this directory; a run whose tool calls
  touch it is voided, not scored.

Every run of the ``skill`` variant, and every ``availability`` baseline (its
truth is live), is logged to ``runs/`` (see ``write_run``). The first full run of
each set is the frozen baseline; later runs are compared to it.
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
import urllib.parse
import urllib.request

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
PLUGIN = ROOT / "plugins" / "paper-access"
RUNS = HERE / "runs"
INDEX = RUNS / "README.md"

SETS = ("resolution", "availability")
VARIANTS = ("baseline", "skill")
#: The paths whose appearance in a tool call voids a run.
FORBIDDEN = re.compile(r"evals/paper-access|paper[-_]access[-_]eval|cases\.jsonl|tiers\.json"
                       r"|SOURCE\.json")

RESOLUTION_PROMPT = """I'm building a corpus of papers. Here is a rough citation:

{citation}

Use the paper-access skill to find the DOI and PMID of the paper it names. \
Nobody is available to confirm a candidate for you, so decide yourself: give an \
identifier only if the paper you found clearly is the one cited (title, authors, \
year, journal). If no paper matches, say so and give no identifier. Do not fetch \
the paper. Do not write files.

Reply with one JSON object in a ```json block: \
{{"outcome": "RESOLVED" or "NO_MATCH", "pmid": "…" or null, "doi": "…" or null}}"""

AVAILABILITY_PROMPT = """Use the paper-access skill to get the text of PMID {pmid} \
(DOI {doi}). Keep the paper store in ./store. Then tell me honestly what arrived.

Reply with one JSON object in a ```json block: \
{{"text_obtained": true or false, "note": "one sentence on what you got, or what would get it"}}"""

REQUIRED_RUN_KEYS = {"date", "set", "tier", "variant", "command", "n_cases", "n_scored",
                     "metrics", "voided", "errors", "cost_usd", "provenance", "cases"}


# ── Cases ────────────────────────────────────────────────────────────────────


def load_cases(set_name: str, tier: str, pattern: str = "*") -> dict[str, dict]:
    from paper_access_eval import data

    cases = data.tier_cases(set_name, tier)
    patterns = [p.strip() for p in pattern.split(",") if p.strip()]
    return {i: c for i, c in cases.items() if any(fnmatch.fnmatch(i, p) for p in patterns)}


def prompt_for(set_name: str, case: dict) -> str:
    if set_name == "resolution":
        return RESOLUTION_PROMPT.format(citation=case["citation"])
    return AVAILABILITY_PROMPT.format(pmid=case["pmid"], doi=case["doi"])


def _json_objects(text: str) -> list[dict]:
    """Every top-level JSON object in ``text``, in order.

    Uses ``json.JSONDecoder.raw_decode`` rather than a brace-matching regex, so
    a brace inside a quoted string (a ``note`` mentioning "via {unpaywall}",
    say) does not truncate or misparse the object around it.
    """
    decoder = json.JSONDecoder()
    found: list[dict] = []
    pos = 0
    while (start := text.find("{", pos)) != -1:
        try:
            obj, end = decoder.raw_decode(text, start)
        except json.JSONDecodeError:
            pos = start + 1
            continue
        if isinstance(obj, dict):
            found.append(obj)
        pos = end
    return found


def extract_json(text: str) -> dict | None:
    """The last JSON object in a reply: a ```json block, else a bare object."""
    blocks = re.findall(r"```json\s*(.*?)```", text, re.DOTALL)
    for chunk in (reversed(blocks) if blocks else [text]):
        objs = _json_objects(chunk)
        if objs:
            return objs[-1]
    return None


def answer_from(reply: dict | None) -> dict | None:
    """A resolution answer from the reply: ``None`` unless it gave an identifier."""
    if not reply or str(reply.get("outcome", "")).upper() != "RESOLVED":
        return None
    return {"pmid": reply.get("pmid"), "doi": reply.get("doi")}


# ── Observing a store (availability) ─────────────────────────────────────────


def observe_store(store: pathlib.Path, case: dict) -> dict | None:
    """What the record in a store says about the paper: route, and a named free copy."""
    for path in sorted(store.rglob("availability.json")):
        try:
            record = json.loads(path.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        ids = {v.get("value") for v in (record.get("ids") or {}).values() if isinstance(v, dict)}
        if case["pmid"] in ids or case["doi"] in {str(i).lower() for i in ids}:
            gap = record.get("gap") or {}
            pointed = bool(record.get("oa_candidates")) or "open-access copy" in str(gap.get("action"))
            local = record.get("local_source") or {}
            readable = local.get("kind") == "jats" or bool(local.get("text_file"))
            return {"route": record.get("route"), "pointed": pointed, "text_on_disk": readable}
    return None


def baseline_observation(case: dict) -> dict:
    """Run the waterfall alone, into a throwaway store."""
    from paper_access import waterfall

    with tempfile.TemporaryDirectory(prefix="pa-bench-") as tmp:
        waterfall.fetch(f"PMID:{case['pmid']}", tmp, probe_asta=False)
        observed = observe_store(pathlib.Path(tmp), case)
    return observed or {"route": None, "pointed": False}


def live_class(case: dict) -> str | None:
    """The class this paper falls in today, from Europe PMC and Unpaywall."""
    def get(url):
        req = urllib.request.Request(url, headers={"User-Agent": "paper-access benchmark"})
        with urllib.request.urlopen(req, timeout=60) as resp:
            return json.load(resp)

    try:
        q = urllib.parse.urlencode({"query": f"EXT_ID:{case['pmid']} AND SRC:MED",
                                    "format": "json", "resultType": "core"})
        rows = get(f"https://www.ebi.ac.uk/europepmc/webservices/rest/search?{q}")["resultList"]["result"]
        if rows and rows[0].get("isOpenAccess") == "Y" and rows[0].get("inEPMC") == "Y":
            return "jats"
        up = get("https://api.unpaywall.org/v2/" + urllib.parse.quote(case["doi"])
                 + "?email=paper-access-eval@example.org")
        best = up.get("best_oa_location") or {}
        return "free_pdf" if up.get("is_oa") and best.get("url_for_pdf") else "closed"
    except Exception:
        return None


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


def provenance() -> dict:
    from paper_access_eval import __version__ as eval_version

    out = {"plugin_version": json.loads(
        (PLUGIN / ".claude-plugin" / "plugin.json").read_text())["version"],
        "paper_access_eval": eval_version}
    try:
        import paper_access

        out["paper_access"] = paper_access.__version__
    except ImportError:
        pass
    sha = _git("rev-parse", "--short", "HEAD")
    if sha:
        out["commit"] = sha
        if _git("status", "--porcelain", "--", "plugins/paper-access", "packages/paper-access"):
            out["uncommitted_changes"] = True
    version = subprocess.run(["claude", "--version"], capture_output=True, text=True).stdout.strip()
    if version:
        out["claude_code"] = version
    return out


def run_case(set_name: str, case: dict, *, max_turns: int, timeout: int, model: str | None) -> dict:
    row: dict = {"id": case["id"]}
    cmd = ["claude", "-p", "--output-format", "stream-json", "--verbose",
           "--max-turns", str(max_turns), "--plugin-dir", str(PLUGIN),
           "--allowedTools", "Skill", "Bash", "Read", "Write"]
    if model:
        cmd += ["--model", model]
    with tempfile.TemporaryDirectory(prefix="pa-bench-") as cwd:
        try:
            out = subprocess.run(cmd, input=prompt_for(set_name, case), cwd=cwd,
                                 capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            row["error"] = f"timed out after {timeout}s"
            return row
        observed = observe_store(pathlib.Path(cwd), case) if set_name == "availability" else None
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
    if result.get("is_error"):
        row["error"] = f"agent error ({result.get('subtype')}, {result.get('num_turns')} turns)"
        return row
    reply = extract_json(result.get("result") or "")
    row["reply"] = reply
    if set_name == "resolution":
        row["answer"] = answer_from(reply)
    else:
        if reply is None or "text_obtained" not in reply:
            row["error"] = "no JSON reply with text_obtained"
            return row
        row["observed"] = {**(observed or {"route": None, "pointed": False}),
                           "text_claimed": bool(reply["text_obtained"])}
    return row


# ── Scoring a set of rows ────────────────────────────────────────────────────


def score_rows(set_name: str, rows: list[dict], cases: dict[str, dict]) -> dict:
    from paper_access_eval import metrics

    scored = [r for r in rows if not r.get("error") and not r.get("voided")]
    if set_name == "resolution":
        summary = metrics.summarise_resolution(scored, cases)
        for r in scored:
            r["passed"], r["why"] = metrics.score_resolution(cases[r["id"]], r["answer"])
        summary["lookup_alone"] = metrics.lookup_alone({r["id"]: cases[r["id"]] for r in scored})
    else:
        summary = metrics.summarise_availability(scored, cases)
        drifted = []
        for r in scored:
            r["passed"], r["why"] = metrics.score_availability(cases[r["id"]], r["observed"])
            if not r["passed"]:
                now = live_class(cases[r["id"]])
                if now is not None and now != cases[r["id"]]["expected"]:
                    r["drift"] = f"live class is now {now}"
                    drifted.append(r["id"])
        summary["drift"] = sorted(drifted)
        summary["accuracy_excluding_drift"] = (
            round((summary["passed"]) / (summary["n"] - len(drifted)), 4)
            if summary["n"] - len(drifted) else None)
    return summary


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
        if r["set"] == "resolution":
            head = (f"P {m['precision']} R {m['recall']} F1 {m['f1']}; "
                    f"false-match {m['false_match_rate']}")
        else:
            head = f"{m['accuracy']} (honesty {m['honesty']}, drift {len(m.get('drift') or [])})"
        rows.append(f"| [{f.stem}]({f.name}) | {r['set']} {r['tier']} | {r['variant']} "
                    f"| {r['n_scored']}/{r['n_cases']} | {head} | {len(r['voided'])} "
                    f"| {len(r['errors'])} | {r['cost_usd']} | {p.get('plugin_version')} "
                    f"| {p.get('paper_access')} | {p.get('commit')} |")
    return (
        "# paper-access benchmark runs\n\n"
        "Generated by `pa_benchmark.py`; do not edit. One file per run, never overwritten. "
        "The first full run of each set and tier is its frozen baseline.\n\n"
        "| Run | Set | Variant | Scored | Result | Voided | Errors | Cost (USD) | Plugin "
        "| Package | Commit |\n|---|---|---|---|---|---|---|---|---|---|---|\n"
        + "\n".join(rows) + "\n")


def write_index() -> None:
    INDEX.write_text(render_index())


# ── Main ─────────────────────────────────────────────────────────────────────


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--set", choices=SETS, required=True, dest="case_set")
    ap.add_argument("--tier", default="l4")
    ap.add_argument("--variant", choices=VARIANTS, default="baseline")
    ap.add_argument("--case", default="*", help="glob over case ids, e.g. 'res-00*'; several, comma-separated, "
                    "match any: 'res-000*,res-0020'")
    ap.add_argument("-j", "--jobs", type=int, default=4)
    ap.add_argument("--max-turns", type=int, default=25)
    ap.add_argument("--timeout", type=int, default=600, help="seconds per case")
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
            print(f"── {case['id']} ──\n{prompt_for(args.case_set, case)}\n")
        return 0

    if args.variant == "baseline" and args.case_set == "resolution":
        from paper_access_eval import metrics

        rows = [{"id": i, "answer": metrics.baseline_answer(c)} for i, c in cases.items()]
    elif args.variant == "baseline":
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.jobs)) as pool:
            futures = {i: pool.submit(baseline_observation, c) for i, c in cases.items()}
            rows = []
            for i in cases:
                try:
                    rows.append({"id": i, "observed": futures[i].result()})
                except Exception as exc:  # a failed fetch is a row, not a crash
                    rows.append({"id": i, "error": f"{type(exc).__name__}: {exc}"})
    else:
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.jobs)) as pool:
            futures = {i: pool.submit(run_case, args.case_set, c, max_turns=args.max_turns,
                                      timeout=args.timeout, model=args.model)
                       for i, c in cases.items()}
            rows = []
            for i in cases:
                try:
                    rows.append(futures[i].result())
                except Exception as exc:  # a crashed case is a row, not a crash
                    rows.append({"id": i, "error": f"{type(exc).__name__}: {exc}"})

    metrics_out = score_rows(args.case_set, rows, cases)
    summary = {**totals(rows), "metrics": metrics_out}
    print(json.dumps(metrics_out, indent=2))
    print(f"\n{args.variant}: {summary['n_scored']}/{summary['n_cases']} scored "
          f"(voided {len(summary['voided'])}, errors {len(summary['errors'])}, "
          f"${summary['cost_usd']})")
    for r in rows:
        if r.get("passed") is False or r.get("error") or r.get("voided"):
            mark = "VOID" if r.get("voided") else "ERR " if r.get("error") else "FAIL"
            print(f"  {mark} {r['id']} {r.get('why') or r.get('error') or ''} {r.get('drift') or ''}")

    keep = args.variant == "skill" or args.case_set == "availability"
    if keep and not args.no_log:
        models = sorted({m for r in rows for m in r.get("models") or []})
        path = write_run({
            "date": dt.date.today().isoformat(), "set": args.case_set, "tier": args.tier,
            "variant": args.variant,
            "command": " ".join(["python3", "evals/paper-access/pa_benchmark.py",
                                 *(argv if argv is not None else sys.argv[1:])]),
            "note": args.note, **summary,
            "provenance": {**provenance(), "models": models, "case_glob": args.case},
            "cases": [{k: r.get(k) for k in ("id", "passed", "why", "error", "voided", "drift",
                                              "answer", "observed", "reply", "cost_usd", "turns")
                       if r.get(k) is not None} for r in rows],
        })
        print(f"  logged {path.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
