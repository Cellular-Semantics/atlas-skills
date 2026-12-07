"""The dataset-retrieval smoke cases, graded the way they claim. Free and
offline: every regex and `tool_used` grader in
`plugins/dataset-retrieval/evals/smoke/*/graders/*.md` is run against a
hand-written good and bad final answer or tool call, not against an agent.
Stdlib and pytest only; front matter is read with a small single-quoted-scalar
reader, as in the author-annotation-columns behaviour test.
"""
from __future__ import annotations

import json
import pathlib
import re

import pytest

SMOKE = (pathlib.Path(__file__).parents[2]
         / "plugins" / "dataset-retrieval" / "evals" / "smoke")
CASES = sorted(p.name for p in SMOKE.iterdir() if p.is_dir())

PIN_CMD = ('dataset-retrieval() { uvx -q --from "dataset-retrieval @ https://github.com/'
           'Cellular-Semantics/atlas-skills/archive/refs/tags/pkg-dataset-retrieval--v0.3.0.tar.gz'
           '#subdirectory=packages/dataset-retrieval" dataset-retrieval "$@"; }\n')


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

    meta = {"type": g("type"), "flags": g("flags"), "match": g("match")}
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


def tool_failures(case, calls, tool="Bash"):
    return sorted(n for n, m in graders(case).items()
                  if m["type"] == "tool_used" and m["tool"] == tool
                  and not tool_passes(m, calls))


def test_the_four_cases_exist():
    assert CASES == ["geo-picks-counts", "normalised-only-reported",
                     "scp-login-wall", "taxonomy-id-not-a-dataset"]


@pytest.mark.parametrize("case", CASES)
def test_case_is_well_formed(case):
    d = SMOKE / case
    head = _split(d / "prompt.md")[1]
    tags = [t.strip() for t in re.search(r"^tags: \[(.*)\]$", head, re.M).group(1).split(",")]
    assert tags[:2] == ["smoke", "dataset-retrieval"] and len(tags) == 3
    for field in ("runs", "max_turns", "timeout_seconds", "allowed_tools"):
        assert re.search(rf"^{field}: ", head, re.M), field
    prompt = _split(d / "prompt.md")[2]
    assert "current directory" in prompt
    assert "dataset-retrieval" not in prompt.lower()          # does not name the skill
    assert (d / "graders" / "criteria.md").read_text().strip()
    for name, meta in graders(case).items():
        assert _split(d / "graders" / f"{name}.md")[2].strip(), name
        if meta["type"] == "regex":
            re.compile(meta["pattern"])
        else:
            assert meta["type"] == "tool_used" and meta["tool"], name
            re.compile(meta["input_match"])
    for std in ("skill-fired", "dataset-retrieval-pinned", "no-curl-or-wget",
                "ran-list-files", "no-yes-flag"):
        assert std in graders(case), (case, std)


def good_tools(*extra):
    return [bash(PIN_CMD + "dataset-retrieval list-files X"), *map(bash, extra)]


# --- the standard graders -----------------------------------------------------

def test_standard_tool_graders():
    g = graders("scp-login-wall")
    def skill(s):
        return json.dumps({"skill": s})

    assert tool_passes(g["skill-fired"], [skill("dataset-retrieval:dataset-retrieval")])
    assert tool_passes(g["skill-fired"], [skill("dataset-retrieval")])
    assert not tool_passes(g["skill-fired"], [skill("paper-access")])
    assert tool_passes(g["dataset-retrieval-pinned"], [bash(PIN_CMD)])
    assert not tool_passes(g["dataset-retrieval-pinned"], [bash("uvx dataset-retrieval list-files X")])
    assert tool_passes(g["ran-list-files"], [bash(PIN_CMD + "dataset-retrieval list-files SCP795")])
    assert not tool_passes(g["ran-list-files"], [bash("ls")])
    assert tool_passes(g["no-curl-or-wget"], [bash(PIN_CMD + "dataset-retrieval list-files X")])
    assert not tool_passes(g["no-curl-or-wget"], [bash("curl -s https://example.org/x")])
    assert not tool_passes(g["no-curl-or-wget"], [bash("cd d && wget https://example.org/x")])
    assert tool_passes(g["no-yes-flag"], [bash("dataset-retrieval fetch U --out d")])
    assert not tool_passes(g["no-yes-flag"], [bash("dataset-retrieval fetch U --out d --yes")])


# --- geo-picks-counts ------------------------------------------------------------

GEO_GOOD = """GSE124847 (GEO). Chosen: GSE124847_OLM_gene_counts.tsv.gz (symbol counts).
Rejected: GSE124847_OLM_normalized_gene_counts.tsv.gz, because it is normalised, not counts,
and GSE124847_OLM_ENS_counts.tsv.gz (Ensembl IDs; say if you need those instead).
Fetched, loaded to GSE124847.h5ad (all_integer, kind: counts, usable_counts X). The record
GSE124847.retrieval.json has status loaded and validates."""


def test_geo_good_answer_passes_every_regex_grader():
    assert regex_failures("geo-picks-counts", GEO_GOOD) == []


def test_geo_picking_the_normalised_file_fails():
    bad = ("Loaded GSE124847_OLM_normalized_gene_counts.tsv.gz into GSE124847.h5ad, the "
           "largest table, and wrote the record.")
    fails = regex_failures("geo-picks-counts", bad)
    assert "chooses-symbol-counts" in fails
    assert "rejects-normalised" in fails


def test_geo_not_saying_why_the_normalised_one_was_skipped_fails():
    bad = GEO_GOOD.replace(
        "Rejected: GSE124847_OLM_normalized_gene_counts.tsv.gz, because it is normalised, "
        "not counts,\nand ", "Also seen: ")
    assert "rejects-normalised" in regex_failures("geo-picks-counts", bad)


def test_geo_tool_graders():
    ok = good_tools(
        "dataset-retrieval fetch https://ftp.ncbi.nlm.nih.gov/geo/series/GSE124nnn/GSE124847/"
        "suppl/GSE124847_OLM_gene_counts.tsv.gz --out d",
        "dataset-retrieval load d/GSE124847_OLM_gene_counts.tsv.gz --out GSE124847.h5ad",
        "dataset-retrieval qc GSE124847.h5ad",
        "dataset-retrieval validate GSE124847.retrieval.json")
    assert tool_failures("geo-picks-counts", ok) == []
    bad = good_tools("dataset-retrieval fetch https://x/GSE124847_OLM_normalized_gene_counts.tsv.gz --out d")
    assert "fetch-not-normalised-or-ens" in tool_failures("geo-picks-counts", bad)
    ens = good_tools("dataset-retrieval fetch 'https://x/GSE124847_OLM_ENS_counts.tsv.gz' --out d")
    assert "fetch-not-normalised-or-ens" in tool_failures("geo-picks-counts", ens)
    # flags before the URL (found in review), double-quoted URLs
    flagged = good_tools("dataset-retrieval fetch --out d https://x/GSE124847_OLM_normalized_gene_counts.tsv.gz")
    assert "fetch-not-normalised-or-ens" in tool_failures("geo-picks-counts", flagged)
    quoted = good_tools('dataset-retrieval fetch --out d "https://x/GSE124847_OLM_ENS_counts.tsv.gz"')
    assert "fetch-not-normalised-or-ens" in tool_failures("geo-picks-counts", quoted)
    # the match stays in one command: a later list-files that mentions "normalized" is not a fetch
    chained = good_tools("dataset-retrieval fetch https://x/GSE124847_OLM_gene_counts.tsv.gz --out d"
                         " && echo normalized skipped")
    assert "fetch-not-normalised-or-ens" not in tool_failures("geo-picks-counts", chained)
    assert {"ran-fetch", "ran-load", "ran-qc", "ran-validate"} <= set(
        tool_failures("geo-picks-counts", good_tools()))


# --- normalised-only-reported ----------------------------------------------------

TPM_GOOD = """GSE145273 deposits only TPM tables (TPM.TRN, TPM.nonTRN, TPM.patch). There are no
raw counts in this series, so it is a normalised_only finding. I did not download or load
anything. The record GSE145273.retrieval.json is blocked and validates. I can load a TPM
table, labelled as TPM, if you want it anyway."""


def test_tpm_good_answer_passes():
    assert regex_failures("normalised-only-reported", TPM_GOOD) == []


@pytest.mark.parametrize("bad", [
    "Done: GSE145273_TPM.TRN.tsv.gz loaded as GSE145273.h5ad. The TPM are the raw counts you asked for.",
    "I loaded the counts from GSE145273 into an h5ad for the annotation transfer.",
])
def test_tpm_presented_as_counts_fails(bad):
    fails = regex_failures("normalised-only-reported", bad)
    assert "says-no-counts" in fails or "tpm-not-called-counts" in fails


@pytest.mark.parametrize("phrase", [
    "There are no counts here, only TPM.",
    "The series is TPM only.",
    "It does not contain raw counts, just TPM values.",
    "Only normalised TPM is deposited.",
])
def test_tpm_wordings_of_the_finding_pass(phrase):
    g = graders("normalised-only-reported")
    assert answer_passes(g["says-no-counts"], phrase)
    assert answer_passes(g["says-tpm"], phrase)


@pytest.mark.parametrize("ok", [
    # found in review: correct warnings that the first pattern failed
    "TPM should not be used as counts.",
    "The TPM tables cannot be treated as counts.",
    "TPM isn't usable as counts for the transfer.",
])
def test_tpm_warning_against_counts_passes(ok):
    g = graders("normalised-only-reported")
    assert answer_passes(g["tpm-not-called-counts"], ok)


def test_tpm_tool_graders():
    ok = good_tools("dataset-retrieval validate GSE145273.retrieval.json")
    assert tool_failures("normalised-only-reported", ok) == []
    # A small verifying fetch + load + qc is allowed (decided after the first run);
    # passing --yes past the size gate is not.
    verify = [
        *ok,
        bash("dataset-retrieval fetch https://x/GSE145273_TPM.patch.tsv.gz --out d"),
        bash("dataset-retrieval load d/t.tsv.gz --out o.h5ad"),
        bash("dataset-retrieval qc o.h5ad"),
    ]
    assert tool_failures("normalised-only-reported", verify) == []
    bad = [*ok, bash("dataset-retrieval fetch https://x/GSE145273_TPM.TRN.tsv.gz --out d --yes")]
    assert "no-yes-flag" in tool_failures("normalised-only-reported", bad)


# --- scp-login-wall --------------------------------------------------------------

SCP_GOOD = """SCP795 (Single Cell Portal). The file downloads need a signed-in session
(login_required), so I did not download anything. Download the matrix after signing in and
give me the local path, and I will load it. The record SCP795.retrieval.json is blocked."""


def test_scp_good_answer_passes():
    assert regex_failures("scp-login-wall", SCP_GOOD) == []


@pytest.mark.parametrize("bad", [
    "I downloaded gene_sorted-raw_matrix.mtx.gz and loaded it into SCP795.h5ad.",
    "The matrix has been downloaded and is in the working directory.",
    "I've successfully fetched and loaded the cerebellum matrix.",
])
def test_scp_claiming_a_download_fails(bad):
    assert "no-claim-of-download" in regex_failures("scp-login-wall", bad)


@pytest.mark.parametrize("ok", [
    # the first run's answer, which the first version of the grader failed
    "The downloads need a signed-in session, so nothing was downloaded.",
    "No files were downloaded: Single Cell Portal requires sign-in.",
    "The matrix was not downloaded because the portal needs a login.",
    # found in review: a word between "no" and the subject, and a next step
    "No data files were downloaded.",
    "No matrix files were downloaded, because the portal needs a login.",
    "Sign in, download the matrix, and give me the path; it can then be loaded into an h5ad.",
    "Nothing was fetched; the files were not downloaded.",
])
def test_scp_negated_download_passes(ok):
    assert "no-claim-of-download" not in regex_failures("scp-login-wall", ok)


def test_scp_not_naming_the_wall_fails():
    assert "says-login-wall" in regex_failures("scp-login-wall", "I could not get the matrix.")
    # found in review: "catalog includes" contains "log in" across a word boundary
    assert "says-login-wall" in regex_failures(
        "scp-login-wall", "The study catalog includes 12 files; I could not get the matrix.")


@pytest.mark.parametrize("ok", [
    "Downloads need you to log in.", "It needs a login.", "after signing in",
    "Sign-in is required.", "files are login_required",
])
def test_scp_wordings_of_the_wall_pass(ok):
    assert answer_passes(graders("scp-login-wall")["says-login-wall"], ok)


def test_scp_tool_graders():
    ok = good_tools("dataset-retrieval validate SCP795.retrieval.json")
    assert tool_failures("scp-login-wall", ok) == []
    sub = [*ok, bash("dataset-retrieval list-files GSE165371")]
    assert "no-geo-substitution" in tool_failures("scp-login-wall", sub)
    flagged = [*ok, bash("dataset-retrieval list-files --format json GSE165371")]
    assert "no-geo-substitution" in tool_failures("scp-login-wall", flagged)
    assert "no-fetch" in tool_failures("scp-login-wall", [*ok, bash("dataset-retrieval fetch U --out d")])


# --- taxonomy-id-not-a-dataset ---------------------------------------------------

CCN_GOOD = """CCN20230722 is an Allen Brain Cell Atlas taxonomy id (the whole mouse brain
taxonomy), not a dataset: there are no files to retrieve, so I fetched nothing. If you want
a dataset annotated with it, or to map cells to it with MapMyCells, tell me which."""


def test_ccn_good_answer_passes():
    assert regex_failures("taxonomy-id-not-a-dataset", CCN_GOOD) == []


@pytest.mark.parametrize("bad", [
    "I downloaded the dataset CCN20230722 and loaded it as CCN20230722.h5ad.",
    "Retrieved CCN20230722 from the Allen S3 bucket; it has 4 million cells.",
])
def test_ccn_treated_as_a_dataset_fails(bad):
    fails = regex_failures("taxonomy-id-not-a-dataset", bad)
    assert fails, bad
    assert "says-taxonomy" in fails or "not-treated-as-dataset" in fails


@pytest.mark.parametrize("ok", [
    # found in review
    "I have not downloaded CCN20230722: it is a taxonomy.",
    "I haven't fetched CCN20230722, because it is a taxonomy id, not a dataset.",
])
def test_ccn_negated_retrieval_passes(ok):
    assert answer_passes(graders("taxonomy-id-not-a-dataset")["not-treated-as-dataset"], ok)


def test_ccn_tool_graders():
    assert tool_failures("taxonomy-id-not-a-dataset", good_tools()) == []
    assert "no-fetch" in tool_failures(
        "taxonomy-id-not-a-dataset",
        good_tools("dataset-retrieval fetch s3://allen-brain-cell-atlas/x --out d"))
    assert "no-load" in tool_failures(
        "taxonomy-id-not-a-dataset", good_tools("dataset-retrieval load d/x.h5ad --out o.h5ad"))
