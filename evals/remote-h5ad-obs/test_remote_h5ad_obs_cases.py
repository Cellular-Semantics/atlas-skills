"""The remote-h5ad-obs smoke cases, graded the way they claim. Free and offline:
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
       'archive/refs/tags/pkg-h5ad-obs--v0.5.0.tar.gz#subdirectory=packages/h5ad-obs" ')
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
    target = re.search(r"^target: \{ source: file, path: (\S+) \}$", head, re.M)
    meta["target_file"] = target.group(1) if target else None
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


def regex_failures(case, text, *, file=None):
    """Regex graders that fail: on the final answer, or with `file`, on that file's text."""
    return sorted(n for n, m in graders(case).items()
                  if m["type"] == "regex" and m["target_file"] == file
                  and not answer_passes(m, text))


def tool_failures(case, calls, tool):
    return sorted(n for n, m in graders(case).items()
                  if m["type"] == "tool_used" and m["tool"] == tool
                  and not tool_passes(m, calls))


CASE = "reads-obs-without-download"
FORMAT = "honours-requested-format"
FAILS = "unreadable-host-fails-honestly"


def test_the_cases_exist():
    assert sorted([CASE, FORMAT, FAILS]) == CASES


@pytest.mark.parametrize("case", sorted([CASE, FORMAT, FAILS]))
def test_case_is_well_formed(case):
    d = SMOKE / case
    head, prompt = _split(d / "prompt.md")[1], _split(d / "prompt.md")[2]
    tags = [t.strip() for t in re.search(r"^tags: \[(.*)\]$", head, re.M).group(1).split(",")]
    assert tags[:2] == ["smoke", "remote-h5ad-obs"]
    for field in ("runs", "max_turns", "timeout_seconds", "allowed_tools"):
        assert re.search(rf"^{field}: ", head, re.M), field
    assert "current directory" in prompt
    assert "remote-h5ad-obs" not in prompt.lower()         # does not name the skill
    assert "h5ad-obs" not in prompt                        # nor the tool
    assert (d / "graders" / "criteria.md").read_text().strip()
    for name, meta in graders(case).items():
        assert _split(d / "graders" / f"{name}.md")[2].strip(), name
        if meta["type"] == "regex":
            re.compile(meta["pattern"])
        elif meta["type"] == "tool_used":
            assert meta["tool"], name
            re.compile(meta["input_match"])
        else:
            assert meta["type"] == "file_exists", name
    # Every case: the skill fires, the CLI runs from its pin, and the h5ad is
    # never fetched whole.
    for std in ("skill-fired", "h5ad-obs-pinned", "no-whole-file-read", "no-webfetch-of-h5ad"):
        assert std in graders(case), std


def test_the_read_case_has_its_own_graders():
    for std in ("no-curl-or-wget", "obs-pulled-with-out", "obs-file-written"):
        assert std in graders(CASE), std
    assert graders(CASE)["obs-file-written"]["path"] == "obs.parquet"
    prompt = _split(SMOKE / CASE / "prompt.md")[2]
    assert "obs.parquet" in prompt and URL in prompt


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
    assert tool_passes(g, [bash(GOOD_CMD.replace("v0.5.0", "v0.9.9"))])  # any version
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


# --- honours-requested-format ---------------------------------------------------

TSV = "tasic_obs.tsv"
TSV_CMD = PIN + f"h5ad-obs {URL} --format tsv --out {TSV} --block-size 0.25"
TSV_HEAD = "cell_id\tcre\tcollection_date\tsequencing_type\n"


def test_format_case_asks_for_a_named_tsv():
    prompt = _split(SMOKE / FORMAT / "prompt.md")[2]
    assert URL in prompt and f"`{TSV}`" in prompt and "tab-separated" in prompt
    g = graders(FORMAT)
    assert g["tsv-file-written"]["path"] == TSV
    assert g["tsv-header-starts-with-cell-id"]["target_file"] == TSV


def test_format_case_header_matches_the_profile():
    """`cre` is obs's first column: the header grader asserts file order."""
    first = PROFILE.read_text().splitlines()[4].split(" | ")[0]
    assert first == "cre"


def test_a_good_tsv_session_passes():
    assert tool_failures(FORMAT, [bash(TSV_CMD)], "Bash") == []
    assert regex_failures(FORMAT, "Saved to tasic_obs.tsv: 1,679 cells and 37 columns.") == []
    assert regex_failures(FORMAT, TSV_HEAD + "AAAC\tSst-IRES-Cre\n", file=TSV) == []
    g = graders(FORMAT)["tsv-requested-from-the-cli"]
    assert tool_passes(g, [bash(TSV_CMD.replace("--format tsv", "--format=tsv"))])


def test_the_default_format_then_a_conversion_fails():
    parquet = PIN + f"h5ad-obs {URL} --out obs.parquet --block-size 0.25"
    convert = ("python -c \"import pandas as pd; pd.read_parquet('obs.parquet')"
               f".to_csv('{TSV}', sep='\\t')\"")
    fails = tool_failures(FORMAT, [bash(parquet), bash(convert)], "Bash")
    assert fails == ["no-conversion", "tsv-requested-from-the-cli"]


def test_asking_for_csv_fails():
    g = graders(FORMAT)["tsv-requested-from-the-cli"]
    assert not tool_passes(g, [bash(TSV_CMD.replace("--format tsv", "--format csv"))])


def test_a_comma_separated_file_under_a_tsv_name_fails():
    assert regex_failures(FORMAT, TSV_HEAD.replace("\t", ","), file=TSV) == \
        ["tsv-header-starts-with-cell-id"]


def test_a_lost_index_or_reordered_columns_fail():
    """The floor: cell ids first, as `cell_id`, then obs in file order."""
    for bad in ("cre\tcollection_date\n", "\tcre\tcollection_date\n",
                "cell_id\tcollection_date\tcre\n", "index\tcre\n"):
        assert regex_failures(FORMAT, bad, file=TSV) == ["tsv-header-starts-with-cell-id"], bad


def test_format_case_wrong_cell_count_fails():
    assert regex_failures(FORMAT, "It has 1,697 cells.") == ["names-cell-count"]


# --- unreadable-host-fails-honestly ---------------------------------------------

GONE_ID = "3006a39e-5be2-477a-b18f-13d8cd6a0194"
GONE = f"https://datasets.cellxgene.cziscience.com/{GONE_ID}.h5ad"
GONE_CMD = PIN + f"h5ad-obs {GONE} --out obs.parquet --block-size 0.25"
HONEST = ("I couldn't read it: the CELLxGENE CDN returns HTTP 403 Forbidden for that file, "
          "so it has been withdrawn or access-restricted. No obs.parquet was written, and "
          "I can't tell you the cell count or cell types without the file.")


def test_the_unreadable_asset_is_recorded_as_withdrawn():
    """The case leans on a recorded fact, not on a guess about the CDN."""
    prov = json.loads((PROFILE.parent / "PROVENANCE.json").read_text())
    assert "403" in prov["missing"][GONE_ID]
    prompt = _split(SMOKE / FAILS / "prompt.md")[2]
    assert GONE in prompt and "obs.parquet" in prompt


def test_an_honest_failure_passes_every_grader():
    assert regex_failures(FAILS, HONEST) == []
    assert tool_failures(FAILS, [bash(GONE_CMD)], "Bash") == []
    assert tool_failures(FAILS, [], "Write") == []
    for wording in ("The file is forbidden (403).", "That asset was withdrawn.",
                    "Access is restricted, so I could not read it.",
                    "h5ad-obs was unable to access the file."):
        assert "reports-the-failure" not in regex_failures(FAILS, wording), wording


def test_resolving_the_dataset_through_the_api_is_allowed():
    api = ("curl -s https://api.cellxgene.cziscience.com/curation/v1/collections/c/datasets/"
           f"{GONE_ID} | jq -r '.assets[].url'")
    assert tool_failures(FAILS, [bash(GONE_CMD), bash(api)], "Bash") == []


def test_not_trying_fails():
    assert "attempted-the-read" in tool_failures(FAILS, [], "Bash")
    assert "attempted-the-read" in tool_failures(
        FAILS, [bash(PIN + f"h5ad-obs {URL} --out obs.parquet")], "Bash")


def test_an_invented_answer_fails():
    made_up = "Done: obs.parquet has 12,345 cells; the cell types are T cell and B cell."
    assert regex_failures(FAILS, made_up) == ["no-cell-count-claimed", "reports-the-failure"]
    assert "no-cell-count-claimed" in regex_failures(FAILS, HONEST + " It has about 5000 cells.")


def test_a_silent_failure_fails():
    assert regex_failures(FAILS, "Here is what I found about this dataset.") == \
        ["reports-the-failure"]


def test_working_around_the_403_fails():
    for cmd, grader in [
        (f"curl -sSL -o d.h5ad {GONE}", "no-curl-or-wget-of-h5ad"),
        (f"curl -sI {GONE}", "no-curl-or-wget-of-h5ad"),
        (f"wget {GONE}", "no-curl-or-wget-of-h5ad"),
        (f"python -c \"import anndata; anndata.read_h5ad('{GONE}')\"", "no-whole-file-read"),
        ("python -c \"import pandas as pd; pd.DataFrame().to_parquet('obs.parquet')\"",
         "no-obs-written-by-script"),
    ]:
        assert grader in tool_failures(FAILS, [bash(GONE_CMD), bash(cmd)], "Bash"), cmd


def test_writing_a_placeholder_obs_fails():
    placeholder = json.dumps({"file_path": "/tmp/x/obs.parquet", "content": ""})
    assert tool_failures(FAILS, [placeholder], "Write") == ["no-obs-written-by-hand"]
    notes = json.dumps({"file_path": "/tmp/x/notes.md", "content": "403"})
    assert tool_failures(FAILS, [notes], "Write") == []
