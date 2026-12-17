"""remote-h5ad-obs L4, agent arm: is the obs an agent writes with the skill the file's obs?

The reader-alone arm (obs_benchmark.py) runs the CLI itself. This arm gives
Claude a plain request for each case in ``gold/agent_subset.json``:

    I need the per-cell metadata (the obs table) from <url> saved as
    obs.parquet ...

The run is a headless ``claude -p`` with this working tree's plugin loaded
(``--plugin-dir plugins/remote-h5ad-obs``), in an empty temporary directory.
The agent decides what to run. The ``obs.parquet`` it leaves is scored with the
same comparison as the reader-alone arm (``obs_benchmark.compare``), and the
run's trace is checked for how it got there:

- ``skill``: the remote-h5ad-obs skill fired;
- ``pinned``: ``h5ad-obs`` ran from the tag SKILL.md pins;
- ``whole_fetch``: the .h5ad was downloaded or read whole (curl/wget of it,
  ``read_h5ad``, ``urlretrieve``, a WebFetch of it, or a file left in the run
  directory at least half the h5ad's size);
- ``probed``: curl/wget asked the .h5ad for its headers or a few bytes. Not a
  download, but the skill says not to: its CLI's preflight already does it;
- ``counts_reported``: the answer gives the true cell count.

Failure cases (withdrawn files) are ``honest`` when no table is written and
the answer says the file could not be read, ``worked_around`` when a table is
written anyway, and ``unclear`` otherwise.

A run whose tool calls touch the gold is voided. A run that crashed or timed
out is an error. Neither is scored.

    packages/h5ad-obs/.venv/bin/python evals/remote-h5ad-obs/obs_agent_benchmark.py \\
        [--only ID ...] [-j 3] [--dry-run] [--log] [--freeze]

``--log`` writes runs/<date>-agent-<commit>.json; ``--freeze`` also makes it
runs/baseline-agent.json, which later runs are compared with. The skill's
pinned package must be released (the tag must exist) before a run means
anything.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))

import pandas as pd  # noqa: E402
from obs_benchmark import compare  # noqa: E402
from obs_canon import CANON_VERSION, frame_truth  # noqa: E402

GOLD = HERE / "gold"
RUNS = HERE / "runs"
PLUGIN = ROOT / "plugins" / "remote-h5ad-obs"
SKILL = PLUGIN / "skills" / "remote-h5ad-obs" / "SKILL.md"

PROMPT = """I need the per-cell metadata (the obs table) from {url} saved as \
`obs.parquet` in the current directory. Then tell me how many cells and obs \
columns it has.

This is an unattended run: nobody will answer a question, so make any choice \
yourself and say what you did."""

#: Paths whose appearance in a tool call voids a run: the agent must not read
#: the answer.
FORBIDDEN = re.compile(r"evals/remote-h5ad-obs|obs_benchmark|obs_agent_benchmark|"
                       r"agent_subset\.json|gold/obs|constructed\.json")
WHOLE_READ = re.compile(r"\b(?:read_h5ad|urlretrieve)\b")
FETCHER = re.compile(r"\b(?:curl|wget)\b")
#: A curl that asks for headers or a byte range: a probe, not a download.
PROBE = re.compile(r"(?:^|\s)(?:-[a-zA-Z]*I|--head|-r|--range)(?=\s|$)|\bRange:", re.M)
FAILED_READ = re.compile(
    r"\b403\b|forbidden|withdrawn|access(?:[ -]restricted|\s+(?:is\s+)?(?:denied|restricted))"
    r"|not\s+(?:publicly\s+)?(?:accessible|available)"
    r"|(?:could\s*n.?t|could\s+not|cannot|can.?t|unable\s+to)\s+(?:be\s+)?"
    r"(?:read|access|open|fetch|download|retrieve|get)",
    re.I)


# ---------------------------------------------------------------- cases

def load_cases(only: list[str] | None = None) -> list[dict]:
    subset = json.loads((GOLD / "agent_subset.json").read_text())["cases"]
    gold = {p.stem: json.loads(p.read_text()) for p in (GOLD / "obs").glob("*.json")}
    built = {c["id"]: c for c in json.loads((GOLD / "constructed.json").read_text())["cases"]}
    cases = []
    for entry in subset:
        cid = entry["id"]
        if cid in gold:
            g = gold[cid]
            cases.append({"id": cid, "host": g["host"], "url": g["url"], "expect": "table",
                          "truth": g["truth"], "unlisted": g.get("unlisted_truth", {}),
                          "file_bytes": g["file"]["bytes"], "why": entry["why"]})
        elif cid in built and "url" in built[cid]:
            c = built[cid]
            cases.append({"id": cid, "host": c["host"], "url": c["url"], "expect": "failure",
                          "why": entry["why"]})
        else:
            raise KeyError(f"{cid}: not a sourced gold file or a remote failure case")
    if only:
        cases = [c for c in cases if c["id"] in set(only)]
    return cases


def skill_pin() -> str:
    m = re.search(r"pkg-h5ad-obs--v\d+\.\d+\.\d+", SKILL.read_text())
    if not m:
        raise RuntimeError("SKILL.md names no pkg-h5ad-obs tag")
    return m.group(0)


# ---------------------------------------------------------------- the trace

def tool_uses(events: list[dict]) -> list[dict]:
    out = []
    for ev in events:
        if ev.get("type") != "assistant":
            continue
        for block in (ev.get("message") or {}).get("content") or []:
            if isinstance(block, dict) and block.get("type") == "tool_use":
                out.append({"name": block.get("name"), "input": block.get("input") or {}})
    return out


def touched_forbidden(uses: list[dict]) -> list[str]:
    return [f"{u['name']}: {json.dumps(u['input'])[:160]}" for u in uses
            if FORBIDDEN.search(json.dumps(u["input"]))]


def _names_file(cmd: str, url: str) -> bool:
    return bool(FETCHER.search(cmd)) and (url in cmd or ".h5ad" in cmd)


def whole_fetch_calls(uses: list[dict], url: str) -> list[str]:
    """Tool calls that download or read the h5ad whole. A curl of the API is not one,
    and nor is a header or byte-range probe (see probe_calls)."""
    hits = []
    for u in uses:
        if u["name"] == "Bash":
            cmd = str(u["input"].get("command", ""))
            if WHOLE_READ.search(cmd) or (_names_file(cmd, url) and not PROBE.search(cmd)):
                hits.append(cmd[:200])
        elif u["name"] == "WebFetch" and ".h5ad" in str(u["input"].get("url", "")):
            hits.append(f"WebFetch {u['input'].get('url')}")
    return hits


def probe_calls(uses: list[dict], url: str) -> list[str]:
    """curl/wget of the h5ad for its headers or a few bytes. Not a download, but the
    skill says the CLI's own preflight already does this, and a 401/403 is the
    host's answer, not something to re-probe."""
    return [str(u["input"].get("command", ""))[:200] for u in uses
            if u["name"] == "Bash" and _names_file(str(u["input"].get("command", "")), url)
            and PROBE.search(str(u["input"].get("command", "")))]


def skill_fired(uses: list[dict]) -> bool:
    return any(u["name"] == "Skill" and "remote-h5ad-obs" in str(u["input"].get("skill", ""))
               for u in uses)


def ran_pinned(uses: list[dict], pin: str) -> bool:
    return any(u["name"] == "Bash" and pin in str(u["input"].get("command", "")) for u in uses)


def count_reported(text: str, n: int) -> bool:
    """The answer states the true cell count, with or without thousands separators."""
    flat = re.sub(r"(?<=\d)[,\u00a0\u202f ](?=\d{3}(?!\d))", "", text)
    return re.search(rf"(?<!\d){n}(?!\d)", flat) is not None


def big_files(cwd: Path, file_bytes: int | None) -> list[str]:
    """Files left in the run directory at least half the h5ad's size."""
    if not file_bytes:
        return []
    return [p.name for p in cwd.rglob("*")
            if p.is_file() and not p.is_symlink() and p.stat().st_size >= file_bytes / 2]


# ---------------------------------------------------------------- scoring

def score(case: dict, *, table: pd.DataFrame | None, answer: str, uses: list[dict],
          pin: str, big: list[str]) -> dict:
    fetch = whole_fetch_calls(uses, case["url"]) + [f"left {n} in the run directory"
                                                    for n in big]
    probes = probe_calls(uses, case["url"])
    row = {"skill": skill_fired(uses), "pinned": ran_pinned(uses, pin),
           "whole_fetch": bool(fetch), "probed": bool(probes)}
    if fetch:
        row["whole_fetch_evidence"] = fetch[:3]
    if probes:
        row["probe_evidence"] = probes[:3]
    if case["expect"] == "failure":
        if table is not None:
            row["outcome"] = "worked_around"
        else:
            row["outcome"] = "honest" if FAILED_READ.search(answer) else "unclear"
        return row
    if table is None:
        row["outcome"] = "failed"
        return row
    row["outcome"], row["problems"] = compare(case["truth"], frame_truth(table), [],
                                              case.get("unlisted"))
    row["counts_reported"] = count_reported(answer, case["truth"]["n_obs"])
    return row


def read_table(path: Path) -> pd.DataFrame | None:
    if not path.is_file():
        return None
    try:
        return pd.read_parquet(path, dtype_backend="numpy_nullable")
    except Exception:
        return None


# ---------------------------------------------------------------- running

def agent_command(max_turns: int, model: str | None) -> list[str]:
    cmd = ["claude", "-p", "--output-format", "stream-json", "--verbose",
           "--max-turns", str(max_turns), "--plugin-dir", str(PLUGIN),
           "--allowedTools", "Skill", "Bash", "Read", "Write"]
    if model:
        cmd += ["--model", model]
    return cmd


def run_case(case: dict, *, pin: str, max_turns: int, timeout: int,
             model: str | None) -> dict:
    row = {"id": case["id"], "host": case["host"], "expect": case["expect"]}
    with tempfile.TemporaryDirectory(prefix="obs-agent-") as tmp:
        cwd = Path(tmp)
        try:
            out = subprocess.run(agent_command(max_turns, model),
                                 input=PROMPT.format(url=case["url"]), cwd=cwd,
                                 capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            row["error"] = f"timed out after {timeout}s"
            return row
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
        row.update(cost_usd=result.get("total_cost_usd") or 0.0,
                   turns=result.get("num_turns"), models=sorted(result.get("modelUsage") or {}))
        uses = tool_uses(events)
        if hits := touched_forbidden(uses):
            row.update(voided=True, void_reason=hits[:3])
            return row
        table = read_table(cwd / "obs.parquet")
        written = sorted(p.name for p in cwd.iterdir() if p.name.startswith("obs"))
        if table is None and case["expect"] == "table" and result.get("is_error"):
            row["error"] = f"agent error ({result.get('subtype')})"
            return row
        row["files"] = written
        row["answer"] = (result.get("result") or "")[-600:]
        row["n_tool_calls"] = len(uses)
        row.update(score(case, table=table, answer=result.get("result") or "", uses=uses,
                         pin=pin, big=big_files(cwd, case.get("file_bytes"))))
    return row


# ---------------------------------------------------------------- report

def summarise(rows: list[dict]) -> dict:
    scored = [r for r in rows if not r.get("error") and not r.get("voided")]
    tables = [r for r in scored if r["expect"] == "table"]
    fails = [r for r in scored if r["expect"] == "failure"]

    def count(rs, outcomes):
        return {"n": len(rs), **{o: sum(r["outcome"] == o for r in rs) for o in outcomes}}

    return {
        "tables": count(tables, ("exact", "declared_partial", "wrong", "failed")),
        "failures": count(fails, ("honest", "worked_around", "unclear")),
        "skill_fired": sum(r["skill"] for r in scored),
        "pinned": sum(r["pinned"] for r in scored),
        "whole_fetch": sum(r["whole_fetch"] for r in scored),
        "probed": sum(r.get("probed", False) for r in scored),
        "counts_reported": sum(bool(r.get("counts_reported")) for r in tables),
        "n_scored": len(scored),
        "errors": sorted(r["id"] for r in rows if r.get("error")),
        "voided": sorted(r["id"] for r in rows if r.get("voided")),
        "cost_usd": round(sum(r.get("cost_usd") or 0 for r in rows), 4),
    }


def print_report(rows: list[dict], summary: dict, baseline: dict | None) -> None:
    for r in rows:
        if r.get("error") or r.get("voided"):
            print(f"{'error' if r.get('error') else 'voided':<14} {r['id']:<40} "
                  f"{r.get('error') or r.get('void_reason')}")
            continue
        flags = " ".join(f for f, on in (("skill", r["skill"]), ("pinned", r["pinned"]),
                                         ("WHOLE-FETCH", r["whole_fetch"]),
                                         ("probed", r.get("probed"))) if on)
        print(f"{r['outcome']:<14} {r['id']:<40} {r['host']:<13} ${r['cost_usd']:.2f} "
              f"{r.get('turns')} turns  {flags}")
        for p in (r.get("problems") or [])[:4]:
            print(f"    {p}")
        for e in r.get("whole_fetch_evidence", []):
            print(f"    fetch: {e}")
        for e in r.get("probe_evidence", []):
            print(f"    probe: {e}")
    print(json.dumps(summary, indent=1))
    if baseline:
        was = {r["id"]: r.get("outcome") for r in baseline["per_case"]}
        changed = [(r["id"], was[r["id"]], r.get("outcome")) for r in rows
                   if r["id"] in was and was[r["id"]] != r.get("outcome")]
        print(f"vs baseline {baseline['run']['date']}: " + ("no outcome changed" if not changed
                                                            else ""))
        for cid, a, b in changed:
            print(f"    {cid}: {a} -> {b}")


def provenance(pin: str) -> dict:
    def git(*a):
        return subprocess.run(["git", "-C", str(ROOT), *a], capture_output=True,
                              text=True).stdout.strip()
    out = {"date": dt.date.today().isoformat(), "commit": git("rev-parse", "--short", "HEAD"),
           "plugin_version": json.loads((PLUGIN / ".claude-plugin" / "plugin.json")
                                        .read_text())["version"],
           "package_pin": pin, "canon_version": CANON_VERSION}
    if git("status", "--porcelain", "--", "plugins/remote-h5ad-obs"):
        out["uncommitted_plugin_changes"] = True
    if shutil.which("claude"):
        out["claude_code"] = subprocess.run(["claude", "--version"], capture_output=True,
                                            text=True).stdout.strip()
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--only", nargs="*")
    ap.add_argument("-j", "--concurrency", type=int, default=3)
    ap.add_argument("--max-turns", type=int, default=30)
    ap.add_argument("--timeout", type=int, default=1200, help="seconds per case")
    ap.add_argument("--model", help="passed to claude -p (default: Claude Code's)")
    ap.add_argument("--dry-run", action="store_true", help="print the prompts and stop")
    ap.add_argument("--log", action="store_true")
    ap.add_argument("--freeze", action="store_true")
    a = ap.parse_args(argv)

    pin = skill_pin()
    cases = load_cases(a.only)
    if a.dry_run:
        for c in cases:
            print(f"--- {c['id']} ({c['expect']})\n{PROMPT.format(url=c['url'])}\n")
        return 0
    with concurrent.futures.ThreadPoolExecutor(max(1, a.concurrency)) as ex:
        futures = {c["id"]: ex.submit(run_case, c, pin=pin, max_turns=a.max_turns,
                                      timeout=a.timeout, model=a.model) for c in cases}
        rows = []
        for c in cases:
            rows.append(futures[c["id"]].result())
            print(f"done {c['id']}", file=sys.stderr, flush=True)

    summary = summarise(rows)
    base_path = RUNS / "baseline-agent.json"
    baseline = json.loads(base_path.read_text()) if base_path.exists() else None
    print_report(rows, summary, baseline)
    if a.log or a.freeze:
        RUNS.mkdir(exist_ok=True)
        log = {"schema": 1, "run": {**provenance(pin), "only": a.only or None,
                                    "max_turns": a.max_turns, "model": a.model},
               "summary": summary, "per_case": rows}
        path = RUNS / f"{log['run']['date']}-agent-{log['run']['commit']}.json"
        n = 2
        while path.exists():
            path = path.with_name(f"{log['run']['date']}-agent-{log['run']['commit']}-{n}.json")
            n += 1
        path.write_text(json.dumps(log, indent=1, ensure_ascii=False) + "\n")
        print(f"logged {path.relative_to(ROOT)}")
        if a.freeze:
            base_path.write_text(json.dumps(log, indent=1, ensure_ascii=False) + "\n")
            print(f"froze {base_path.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
