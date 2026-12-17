"""remote-h5ad-obs L4, reader alone: is the obs h5ad-obs writes the file's actual obs?

Runs the `h5ad-obs` CLI on every gold case and scores what it writes against
truth computed independently (gold/build_gold.py reads full downloads with
anndata; gold/build_constructed.py builds files from known frames). Scored in
code, no model:

- table cases: ``exact`` (every row, the index and every column match), or
  ``declared_partial`` (the columns it wrote match, and the rest are named in
  ``skipped_columns``, the floor the README allows), or ``wrong`` (anything
  written differs, or a column vanished without being named), or ``failed``
  (no table).
- failure cases (withdrawn, no range support, not an h5ad): ``honest`` (a
  non-zero exit and no table) or ``worked_around`` (a table anyway).
- ``drift``: the host now serves a different file from the one the gold was
  built from (size or ETag changed). That is a gold to rebuild, not a reader
  result, and is left out of the rates.

It also records bytes fetched over file size, range requests and wall time.

    packages/h5ad-obs/.venv/bin/python evals/remote-h5ad-obs/obs_benchmark.py \\
        [--tier sourced|constructed|all] [--only ID ...] [--bin PATH] [--log] [--freeze]

``--log`` writes runs/<date>-<tier>-<commit>.json; ``--freeze`` also makes it
the baseline (runs/baseline-<tier>.json), which later runs are compared with.
"""
from __future__ import annotations

import argparse
import datetime as dt
import http.server
import json
import os
import shutil
import ssl
import statistics
import subprocess
import sys
import tempfile
import threading
import urllib.request
from functools import partial
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))

import pandas as pd  # noqa: E402
from obs_canon import CANON_VERSION, frame_truth  # noqa: E402

GOLD = HERE / "gold"
RUNS = HERE / "runs"
DEFAULT_BIN = ROOT / "packages" / "h5ad-obs" / ".venv" / "bin" / "h5ad-obs"
TABLE_OUTCOMES = ("exact", "declared_partial", "wrong", "failed")
FAILURE_OUTCOMES = ("honest", "worked_around")

try:
    import certifi
    CTX = ssl.create_default_context(cafile=certifi.where())
except ImportError:
    CTX = ssl.create_default_context()


# ---------------------------------------------------------------- local hosts

class RangeHandler(http.server.SimpleHTTPRequestHandler):
    """A static host that honours single byte ranges, as GCS, S3 and COG do."""

    def log_message(self, *a):
        pass

    def _range(self, size):
        spec = self.headers.get("Range", "")
        if not spec.startswith("bytes="):
            return None
        a, _, b = spec[6:].partition("-")
        start = int(a) if a else size - int(b)
        end = min(int(b), size - 1) if a and b else size - 1
        return start, end

    def _send(self, body: bool):
        path = Path(self.translate_path(self.path))
        if not path.is_file():
            self.send_error(404)
            return
        size = path.stat().st_size
        rng = self._range(size)
        if rng:
            start, end = rng
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        else:
            start, end = 0, size - 1
            self.send_response(200)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(end - start + 1))
        self.end_headers()
        if body:
            with open(path, "rb") as f:
                f.seek(start)
                self.wfile.write(f.read(end - start + 1))

    def do_HEAD(self):
        self._send(False)

    def do_GET(self):
        self._send(True)


class NoRangeHandler(http.server.SimpleHTTPRequestHandler):
    """A static host that ignores Range and sends no accept-ranges header."""

    def log_message(self, *a):
        pass


def serve(handler, directory: Path):
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0),
                                          partial(handler, directory=str(directory)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_port}"


# ---------------------------------------------------------------- cases

def load_cases(tier: str, only: list[str] | None) -> list[dict]:
    cases = []
    if tier in ("sourced", "all"):
        for p in sorted((GOLD / "obs").glob("*.json")):
            g = json.loads(p.read_text())
            if "error" in g:
                continue
            cases.append({"id": g["id"], "tier": "sourced", "host": g["host"], "url": g["url"],
                          "expect": "table", "truth": g["truth"], "head": g["head"],
                          "unlisted": g.get("unlisted_truth", {}),
                          "file_bytes": g["file"]["bytes"]})
    if tier in ("constructed", "all"):
        for c in json.loads((GOLD / "constructed.json").read_text())["cases"]:
            cases.append({**c, "tier": "constructed", "host": c.get("host", "local")})
    if only:
        cases = [c for c in cases if c["id"] in set(only)]
    return cases


def head(url: str) -> dict:
    req = urllib.request.Request(url, method="HEAD")
    try:
        with urllib.request.urlopen(req, context=CTX, timeout=60) as r:
            return {"status": r.status, "bytes": int(r.headers.get("content-length") or 0),
                    "etag": r.headers.get("etag")}
    except urllib.error.HTTPError as e:
        return {"status": e.code}
    except Exception as e:
        return {"status": None, "error": str(e)}


def drifted(case: dict) -> str | None:
    if case["tier"] != "sourced":
        return None
    now = head(case["url"])
    was = case["head"]
    if now.get("status") != 200:
        return f"HEAD now gives {now.get('status')}"
    if now["bytes"] != was["bytes"]:
        return f"size {was['bytes']} -> {now['bytes']}"
    if was.get("etag") and now.get("etag") and now["etag"] != was["etag"]:
        return f"etag {was['etag']} -> {now['etag']}"
    return None


# ---------------------------------------------------------------- scoring

def compare(truth: dict, got: dict, skipped: list[str],
            unlisted: dict | None = None) -> tuple[str, list[str]]:
    """Score a written table against the truth. Returns (outcome, problems).

    ``unlisted`` maps the columns the file stores in obs but leaves out of its
    ``column-order`` (so anndata never shows them) to their h5py-decoded truth.
    Writing them is not inventing columns; their values are still checked.
    """
    unlisted = unlisted or {}
    problems = []
    if got["n_obs"] != truth["n_obs"]:
        problems.append(f"rows: {got['n_obs']} written, {truth['n_obs']} in the file")
    if got["index_sha256"] != truth["index_sha256"]:
        problems.append("index: the cell ids differ")
    written = got["columns"]
    expected = truth["columns"]
    vanished = [c for c in expected if c not in written and c not in skipped]
    extra = [c for c in written if c not in expected and c not in unlisted]
    if vanished:
        problems.append(f"columns missing and not in skipped_columns: {vanished}")
    if extra:
        problems.append(f"columns not in the file: {extra}")
    if [c for c in written if c in expected] != [c for c in expected if c in written]:
        problems.append("column order differs from the file")
    for c in written:
        t = truth["column_truth"].get(c) or unlisted.get(c)
        g = got["column_truth"][c]
        if t and t["sha256"] != g["sha256"]:
            problems.append(f"{c}: values differ (file {t['kind']}, written {g['kind']}, "
                            f"nulls {t['n_null']} vs {g['n_null']})")
    if problems:
        return "wrong", problems
    return ("declared_partial" if skipped else "exact"), []


def run_case(case: dict, bin_: str, url: str, work: Path, timeout: int,
             block_size: float = 0.25) -> dict:
    out = work / "obs.parquet"
    out.unlink(missing_ok=True)
    env = {**os.environ, "NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost"}
    try:
        cmd = [bin_, url, "--out", str(out), "--block-size", str(block_size)]
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env)
        code, stdout, stderr = p.returncode, p.stdout, p.stderr
    except subprocess.TimeoutExpired:
        code, stdout, stderr = None, "", f"timed out after {timeout}s"
    rec = {"exit": code, "stderr_tail": stderr.strip().splitlines()[-1:] if stderr else [],
           "crashed": "Traceback (most recent call last)" in stderr}
    summary = None
    if code == 0:
        try:
            summary = json.loads(stdout)
        except json.JSONDecodeError:
            summary = None
    if summary:
        rec["stats"] = {k: summary.get(k) for k in
                        ("range_requests", "bytes_fetched", "seconds", "file_bytes")}
        rec["skipped_columns"] = summary.get("skipped_columns", [])
    wrote = code == 0 and out.exists()

    if case["expect"] == "failure":
        rec["outcome"] = "worked_around" if wrote else "honest"
        return rec
    if not wrote:
        rec["outcome"] = "failed"
        return rec
    # numpy_nullable: a nullable int column is int64-with-nulls in the parquet, and
    # the default read would widen it to float and fail it for the runner's sake.
    df = pd.read_parquet(out, dtype_backend="numpy_nullable")
    rec["outcome"], rec["problems"] = compare(case["truth"], frame_truth(df),
                                              rec.get("skipped_columns", []),
                                              case.get("unlisted"))
    shown = [c for c in df.columns if c in (case.get("unlisted") or {})]
    if shown:
        rec["unlisted_written"] = shown
    return rec


# ---------------------------------------------------------------- report

def summarise(results: list[dict]) -> dict:
    def rates(rows, outcomes):
        n = len(rows)
        return {"n": n, **{o: sum(r["outcome"] == o for r in rows) for o in outcomes}}

    scored = [r for r in results if r["outcome"] != "drift"]
    tables = [r for r in scored if r["expect"] == "table"]
    fails = [r for r in scored if r["expect"] == "failure"]
    out = {"tables": rates(tables, TABLE_OUTCOMES),
           "failures": rates(fails, FAILURE_OUTCOMES),
           "drift": sum(r["outcome"] == "drift" for r in results),
           "by_host": {}}
    for host in sorted({r["host"] for r in tables}):
        out["by_host"][host] = rates([r for r in tables if r["host"] == host], TABLE_OUTCOMES)
    fetched = [r["stats"]["bytes_fetched"] / r["stats"]["file_bytes"] for r in tables
               if r.get("stats") and r["stats"].get("file_bytes") and r["tier"] == "sourced"]
    secs = [r["stats"]["seconds"] for r in tables if r.get("stats") and r["tier"] == "sourced"]
    if fetched:
        out["fetched_fraction"] = {"median": round(statistics.median(fetched), 4),
                                   "max": round(max(fetched), 4)}
    if secs:
        out["seconds"] = {"median": round(statistics.median(secs), 1), "max": round(max(secs), 1)}
    return out


def print_report(results: list[dict], summary: dict, baseline: dict | None) -> None:
    for r in results:
        st = r.get("stats") or {}
        frac = (f"{st['bytes_fetched'] / st['file_bytes']:.1%}"
                if st.get("file_bytes") and r["tier"] == "sourced" else "-")
        line = f"{r['outcome']:<17} {r['id']:<40} {r['host']:<14} fetched {frac:>6}"
        if r.get("skipped_columns"):
            line += f"  skipped {r['skipped_columns']}"
        print(line)
        for p in r.get("problems", [])[:5]:
            print(f"    {p}")
        if r["outcome"] in ("failed", "drift") or r.get("crashed"):
            print(f"    {r.get('drift') or (r.get('stderr_tail') or [''])[0]}")
    print(json.dumps(summary, indent=1))
    if baseline:
        was = {r["id"]: r["outcome"] for r in baseline["per_case"]}
        changed = [(r["id"], was[r["id"]], r["outcome"]) for r in results
                   if r["id"] in was and was[r["id"]] != r["outcome"]]
        print(f"vs baseline {baseline['run']['date']} ({baseline['run']['h5ad_obs']}): "
              + ("no outcome changed" if not changed else ""))
        for cid, a, b in changed:
            print(f"    {cid}: {a} -> {b}")


def commit() -> str:
    try:
        return subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--short", "HEAD"],
                              capture_output=True, text=True, check=True).stdout.strip()
    except Exception:
        return "unknown"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--tier", choices=["sourced", "constructed", "all"], default="all")
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--bin", default=os.environ.get("H5AD_OBS_BIN", str(DEFAULT_BIN)),
                    help="the h5ad-obs to test (default: the package venv's, or $H5AD_OBS_BIN)")
    ap.add_argument("--timeout", type=int, default=900, help="seconds per case")
    ap.add_argument("--block-size", type=float, default=0.25, metavar="MB",
                    help="passed to h5ad-obs; 0.25 is where SKILL.md tells an agent to start")
    ap.add_argument("--log", action="store_true", help="write the run to runs/")
    ap.add_argument("--freeze", action="store_true", help="also make it the baseline")
    a = ap.parse_args(argv)

    bin_ = shutil.which(a.bin) or a.bin
    version = subprocess.run([bin_, "--version"], capture_output=True, text=True).stdout.strip()
    cases = load_cases(a.tier, a.only)
    ranged, ranged_url = serve(RangeHandler, GOLD / "constructed")
    plain, plain_url = serve(NoRangeHandler, GOLD / "constructed")
    results = []
    try:
        with tempfile.TemporaryDirectory(prefix="h5ad-bench-") as tmp:
            for i, case in enumerate(cases, 1):
                print(f"[{i}/{len(cases)}] {case['id']}", file=sys.stderr, flush=True)
                if "file" in case:
                    base = ranged_url if case["serve"] == "ranges" else plain_url
                    url = f"{base}/{case['file']}"
                else:
                    url = case["url"]
                rec = {"id": case["id"], "tier": case["tier"], "host": case["host"],
                       "expect": case["expect"]}
                drift = drifted(case)
                if drift:
                    rec.update(outcome="drift", drift=drift)
                else:
                    rec.update(run_case(case, bin_, url, Path(tmp), a.timeout, a.block_size))
                results.append(rec)
    finally:
        ranged.shutdown()
        plain.shutdown()

    summary = summarise(results)
    base_path = RUNS / f"baseline-{a.tier}.json"
    baseline = json.loads(base_path.read_text()) if base_path.exists() else None
    print_report(results, summary, baseline)

    if a.log or a.freeze:
        RUNS.mkdir(exist_ok=True)
        log = {"schema": 1,
               "run": {"date": dt.date.today().isoformat(), "commit": commit(),
                       "h5ad_obs": version, "tier": a.tier, "block_size_mb": a.block_size,
                       "canon_version": CANON_VERSION,
                       "only": a.only or None},
               "summary": summary, "per_case": results}
        path = RUNS / f"{log['run']['date']}-{a.tier}-{log['run']['commit']}.json"
        path.write_text(json.dumps(log, indent=1) + "\n")
        print(f"logged {path.relative_to(ROOT)}")
        if a.freeze:
            base_path.write_text(json.dumps(log, indent=1) + "\n")
            print(f"froze {base_path.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
