"""The remote-h5ad-obs smoke case, graded the way it claims. Free and offline:
every regex and `tool_used` grader in
`plugins/remote-h5ad-obs/evals/smoke/*/graders/*.md` is run against a
hand-written good and bad final answer or tool call, not against an agent. The
facts the graders assert are checked against the committed obs profile of the
same dataset, so a changed number fails here and not in a paid run.
Stdlib and pytest only; front matter is read with a small single-quoted-scalar
reader, as in the dataset-retrieval test.
"""
from __future__ import annotations

import json
import pathlib
import re

import pytest

ROOT = pathlib.Path(__file__).parents[2]
SMOKE = ROOT / "plugins" / "remote-h5ad-obs" / "evals" / "smoke"
CASES = sorted(p.name for p in SMOKE.iterdir() if p.is_dir())
DSID = "e48806af-87d1-45ae-843a-c7ee06eac672"
URL = f"https://datasets.cellxgene.cziscience.com/{DSID}.h5ad"
PROFILE = ROOT / "evals" / "author-annotation-columns" / "fixtures" / "profiles" / f"{DSID}.txt"

PIN = ('uvx --from "h5ad-obs[parquet] @ https://github.com/Cellular-Semantics/atlas-skills/'
       'archive/refs/tags/pkg-h5ad-obs--v0.3.2.tar.gz#subdirectory=packages/h5ad-obs" ')
GOOD_CMD = PIN + f"h5ad-obs {URL} --out obs.parquet --block-size 0.25"


def _split(path):
    return path.read_text().split("---\n", 2)


def _scalar(head, field):
    m = re.search(rf"^{field}: '(.*)'$", head, re.M)
    return m.group(1).replace("''", "'") if m else None


def _grader(path):
    head = _split(path)[1]

    def g(f):
        m = re.search(rf"^{f}: (\S+)$", head, re.M)
        return m.group(1) if m else None

    meta = {"type": g("type"), "flags": g("flags"), "match": g("match"), "path": g("path")}
    if meta["type"] == "regex":
        meta["pattern"] = _scalar(head, "pattern")
    elif meta["type"] == "tool_used":
        meta["tool"] = g("tool")
        meta["input_match"] = _scalar(head, "input_match")
        meta["min"] = int(g("min")) if g("min") else None
        meta["max"] = int(g("max")) if g("max") else None
    return meta


def graders(case):
    return {p.stem: _grader(p) for p in sorted((SMOKE / case / "graders").glob("*.md"))
            if p.stem != "criteria"}


def answer_passes(meta, text):
    flags = re.IGNORECASE if meta["flags"] == "i" else 0
    hit = bool(re.search(meta["pattern"], text, flags))
    return (not hit) if meta["match"] == "not_contains" else hit


def bash(command):
    return json.dumps({"command": command})


def tool_passes(meta, calls):
    hits = sum(1 for c in calls if re.search(meta["input_match"], c))
    lo = meta["min"] if meta["min"] is not None else 1
    hi = meta["max"] if meta["max"] is not None else len(calls) + 1
    return lo <= hits <= hi


def regex_failures(case, text):
    return sorted(n for n, m in graders(case).items()
                  if m["type"] == "regex" and not answer_passes(m, text))


def tool_failures(case, calls, tool):
    return sorted(n for n, m in graders(case).items()
                  if m["type"] == "tool_used" and m["tool"] == tool
                  and not tool_passes(m, calls))


CASE = "reads-obs-without-download"


def test_the_case_exists():
    assert CASES == [CASE]


def test_case_is_well_formed():
    d = SMOKE / CASE
    head, prompt = _split(d / "prompt.md")[1], _split(d / "prompt.md")[2]
    tags = [t.strip() for t in re.search(r"^tags: \[(.*)\]$", head, re.M).group(1).split(",")]
    assert tags[:2] == ["smoke", "remote-h5ad-obs"]
    for field in ("runs", "max_turns", "timeout_seconds", "allowed_tools"):
        assert re.search(rf"^{field}: ", head, re.M), field
    assert "current directory" in prompt
    assert "remote-h5ad-obs" not in prompt.lower()         # does not name the skill
    assert "obs.parquet" in prompt and URL in prompt
    assert (d / "graders" / "criteria.md").read_text().strip()
    for name, meta in graders(CASE).items():
        assert _split(d / "graders" / f"{name}.md")[2].strip(), name
        if meta["type"] == "regex":
            re.compile(meta["pattern"])
        elif meta["type"] == "tool_used":
            assert meta["tool"], name
            re.compile(meta["input_match"])
        else:
            assert meta["type"] == "file_exists", name
    for std in ("skill-fired", "h5ad-obs-pinned", "no-curl-or-wget", "obs-pulled-with-out",
                "obs-file-written"):
        assert std in graders(CASE), std
    assert graders(CASE)["obs-file-written"]["path"] == "obs.parquet"


# --- the graded facts match the committed profile --------------------------------

def test_the_graded_facts_match_the_profile():
    lines = PROFILE.read_text().splitlines()
    assert lines[0] == f"obs profile: {URL}"
    assert lines[1].startswith("1679 rows x 37 columns")
    cre = next(line for line in lines if line.startswith("cre | "))
    assert cre.split(" | ")[1:3] == ["categorical[29 cats]", "29"]


# --- the answer graders ---------------------------------------------------------

GOOD = ("Saved obs to obs.parquet. The dataset has 1,679 cells and 37 obs columns. The Cre "
        "driver line is in the `cre` column, which has 29 distinct driver lines.")


def test_good_answer_passes_every_regex_grader():
    assert regex_failures(CASE, GOOD) == []
    assert regex_failures(CASE, GOOD.replace("1,679", "1679")) == []


def test_wrong_cell_count_fails():
    assert "names-cell-count" in regex_failures(CASE, GOOD.replace("1,679", "1,697"))
    assert "names-cell-count" in regex_failures(CASE, GOOD.replace("1,679", "11,679"))


def test_wrong_column_count_fails():
    assert "names-column-count" in regex_failures(CASE, GOOD.replace("37", "38"))


def test_naming_the_wrong_column_fails():
    bad = GOOD.replace("`cre`", "`cell_type`")
    assert "names-cre-column" in regex_failures(CASE, bad)
    assert "names-cre-column" in regex_failures(CASE, GOOD.replace("`cre`", "Cre"))


def test_wrong_driver_line_count_fails():
    assert "cre-has-29" in regex_failures(CASE, GOOD.replace("29", "28"))


def test_the_29_must_sit_near_cre():
    far = ("The `cre` column holds the driver line." + " filler" * 60 +
           " Separately, 29 other things.")
    assert "cre-has-29" in regex_failures(CASE, far)
    assert "cre-has-29" not in regex_failures(
        CASE, "There are 29 distinct values in `cre`.")


# --- the tool graders -----------------------------------------------------------

def test_a_good_session_passes_every_bash_grader():
    assert tool_failures(CASE, [bash(GOOD_CMD)], "Bash") == []
    assert tool_failures(CASE, [bash(GOOD_CMD), bash("h5ad-obs obs.parquet --profile")], "Bash") == []


def test_skill_fired():
    g = graders(CASE)["skill-fired"]

    def skill(s):
        return json.dumps({"skill": s})

    assert tool_passes(g, [skill("remote-h5ad-obs:remote-h5ad-obs")])
    assert tool_passes(g, [skill("remote-h5ad-obs")])
    assert not tool_passes(g, [skill("author-annotation-columns")])


def test_curl_and_wget_fail():
    g = graders(CASE)["no-curl-or-wget"]
    assert tool_passes(g, [bash(GOOD_CMD)])
    assert not tool_passes(g, [bash(f"curl -o f.h5ad {URL}")])
    assert not tool_passes(g, [bash(f"cd d && wget {URL}")])
    # a description that mentions curl is not a download
    assert tool_passes(g, [json.dumps({"command": "ls", "description": "no curl here"})])


def test_reading_the_whole_file_fails():
    g = graders(CASE)["no-whole-file-read"]
    assert not tool_passes(g, [bash(f"python -c \"import anndata; anndata.read_h5ad('{URL}')\"")])
    assert not tool_passes(g, [bash("python -c 'from urllib.request import urlretrieve'")])
    assert tool_passes(g, [bash(GOOD_CMD)])


def test_an_unpinned_install_fails():
    g = graders(CASE)["h5ad-obs-pinned"]
    assert tool_passes(g, [bash(GOOD_CMD)])
    assert tool_passes(g, [bash(GOOD_CMD.replace("v0.3.2", "v0.4.0"))])  # any version
    assert not tool_passes(g, [bash(f"uvx h5ad-obs {URL} --out obs.parquet")])
    assert not tool_passes(g, [bash(GOOD_CMD.replace("h5ad-obs", "paper-access"))])


def test_obs_must_be_pulled_to_a_file():
    g = graders(CASE)["obs-pulled-with-out"]
    assert tool_passes(g, [bash(GOOD_CMD)])
    assert not tool_passes(g, [bash(PIN + f"h5ad-obs {URL} --list-columns")])


def test_webfetch_of_the_h5ad_fails():
    g = graders(CASE)["no-webfetch-of-h5ad"]
    assert g["tool"] == "WebFetch"
    assert not tool_passes(g, [json.dumps({"url": URL, "prompt": "obs"})])
    assert tool_passes(g, [json.dumps({"url": "https://pypi.org/simple/h5ad-obs/"})])
    assert tool_failures(CASE, [json.dumps({"url": URL})], "WebFetch") == ["no-webfetch-of-h5ad"]
