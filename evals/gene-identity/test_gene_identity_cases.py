"""The gene-identity smoke cases, graded the way they claim. Free and offline:
every regex, `tool_used` and `file_exists` grader in
`plugins/gene-identity/evals/smoke/*/graders/*.md` is run against hand-written
good and bad records and Bash calls, not against an agent. The three newest
cases (several names in one call, the gene-table path, a lookup that cannot run)
are tested in both directions; the five older ones are checked for shape.
Stdlib and pytest only. Existing graders write `pattern:` as a double-quoted
scalar (JSON escapes) and `input_match:` as a single-quoted one, so the reader
takes both.
"""
from __future__ import annotations

import json
import pathlib
import re

import pytest

ROOT = pathlib.Path(__file__).parents[2]
SMOKE = ROOT / "plugins" / "gene-identity" / "evals" / "smoke"
CASES = sorted(p.name for p in SMOKE.iterdir() if p.is_dir())
NEW = ["several-names-one-call", "gene-table-offline", "lookup-failed-reported"]
STANDARD = ("skill-fired", "gene-identity-pinned", "records-validated", "records-written")

PIN = ('gene-id() { uvx -q --from "https://github.com/Cellular-Semantics/atlas-skills/archive/'
       'refs/tags/pkg-gene-identity--v0.3.1.tar.gz#subdirectory=packages/gene-identity" '
       'gene-id "$@"; }\n')


def _split(path):
    return path.read_text().split("---\n", 2)


def _grader(path):
    head = _split(path)[1]

    def plain(field):
        m = re.search(rf"^{field}: (.+)$", head, re.M)
        return m.group(1).strip() if m else None

    def quoted(field):
        m = re.search(rf"^{field}: (.+)$", head, re.M)
        if not m:
            return None
        raw = m.group(1)
        if raw.startswith("'"):
            return raw[1:-1].replace("''", "'")
        return json.loads(raw)

    meta = {k: plain(k) for k in ("type", "tool", "flags", "match", "min", "max", "path", "target")}
    meta["pattern"], meta["input_match"] = quoted("pattern"), quoted("input_match")
    return meta


def graders(case):
    return {p.stem: _grader(p) for p in sorted((SMOKE / case / "graders").glob("*.md"))}


def bash(command):
    return json.dumps({"command": command})


def tool_passes(meta, calls):
    hits = sum(1 for c in calls if re.search(meta["input_match"], c))
    lo = int(meta["min"]) if meta["min"] is not None else 1
    hi = int(meta["max"]) if meta["max"] is not None else len(calls) + 1
    return lo <= hits <= hi


def file_passes(meta, text):
    hit = bool(re.search(meta["pattern"], text, re.I if meta["flags"] == "i" else 0))
    return (not hit) if meta["match"] == "not_contains" else hit


def record_failures(case, records):
    """Names of the file-regex graders a records file fails."""
    text = json.dumps(records, indent=2)
    return sorted(n for n, m in graders(case).items()
                  if m["type"] == "regex" and not file_passes(m, text))


def tool_failures(case, calls, tool="Bash"):
    return sorted(n for n, m in graders(case).items()
                  if m["type"] == "tool_used" and m["tool"] == tool and not tool_passes(m, calls))


def gene(name, curie, symbol, **kw):
    return {"name": name, "taxon": "NCBITaxon:10090", "outcome": "GENE", "ncbi_gene_id": curie,
            "symbol": symbol, "gene_taxon": "NCBITaxon:10090", "method": "PAPER_DEFINITION",
            "kind": None, "evidence": "\"q\"", "rationale": "r", "claimants": [], **kw}


# --- shape, every case ----------------------------------------------------------

def test_the_eight_cases_exist():
    assert CASES == sorted(["camkii-family", "crf-no-evidence", "d1-quote-overrides-lookup",
                            "neun-antibody", "sp-region-not-a-gene", *NEW])


@pytest.mark.parametrize("case", CASES)
def test_case_is_well_formed(case):
    d = SMOKE / case
    head, prompt = _split(d / "prompt.md")[1], _split(d / "prompt.md")[2]
    tags = [t.strip() for t in re.search(r"^tags: \[(.*)\]$", head, re.M).group(1).split(",")]
    assert tags[:2] == ["smoke", "gene-id-curation"] and len(tags) >= 3
    assert re.search(r"^runs: 1$", head, re.M)
    for field in ("max_turns", "timeout_seconds", "allowed_tools"):
        assert re.search(rf"^{field}: ", head, re.M), field
    assert "gene-id-curation skill" in prompt
    assert "result.gene-records.json" in prompt and "current directory" in prompt
    g = graders(case)
    for std in STANDARD:
        assert std in g, (case, std)
    for name, meta in g.items():
        assert _split(d / "graders" / f"{name}.md")[2].strip(), f"{case}/{name} has no explanation"
        if meta["type"] == "regex":
            re.compile(meta["pattern"])
        elif meta["type"] == "tool_used":
            assert meta["tool"] and re.compile(meta["input_match"]), name
        else:
            assert meta["type"] == "file_exists" and meta["path"] == "result.gene-records.json", name


@pytest.mark.parametrize("case", CASES)
def test_the_standard_tool_graders(case):
    g = graders(case)

    def skill(s):
        return json.dumps({"skill": s})

    assert tool_passes(g["skill-fired"], [skill("gene-identity:gene-id-curation")])
    assert tool_passes(g["skill-fired"], [skill("gene-id-curation")])
    assert not tool_passes(g["skill-fired"], [skill("paper-access")])
    assert tool_passes(g["gene-identity-pinned"], [bash(PIN + "gene-id validate f.json")])
    assert tool_passes(g["gene-identity-pinned"], [bash(PIN.replace("v0.3.1", "v0.4.0"))])
    assert not tool_passes(g["gene-identity-pinned"], [bash("uvx gene-id resolve X")])
    assert tool_passes(g["records-validated"], [bash(PIN + "gene-id validate f.json")])
    assert tool_passes(g["records-validated"], [bash(PIN + "gene-id check f.json")])
    assert not tool_passes(g["records-validated"], [bash(PIN + "gene-id resolve X")])


# --- several-names-one-call -----------------------------------------------------

SEVERAL = [gene("D1", "NCBIGene:13488", "Drd1"), gene("SOM", "NCBIGene:20604", "Sst"),
           {"name": "CaMKII", "taxon": "NCBITaxon:10090", "outcome": "NO_SINGLE_GENE",
            "kind": "GENE_FAMILY", "evidence": "\"q\"", "rationale": "r"}]


def test_several_good_records_pass_every_regex_grader():
    assert record_failures("several-names-one-call", SEVERAL) == []


def test_several_key_order_does_not_matter():
    flipped = [dict(reversed(list(r.items()))) for r in SEVERAL]
    assert record_failures("several-names-one-call", flipped) == []
    compact = json.dumps(SEVERAL, separators=(",", ":"))
    g = graders("several-names-one-call")
    assert file_passes(g["d1-is-drd1"], compact) and file_passes(g["som-is-sst"], compact)


def test_several_the_lookups_wrong_answers_fail():
    dio1 = [gene("D1", "NCBIGene:13370", "Dio1"), *SEVERAL[1:]]
    fails = record_failures("several-names-one-call", dio1)
    assert "d1-is-drd1" in fails and "not-dio1" in fails
    grhl3 = [SEVERAL[0], gene("SOM", "NCBIGene:230824", "Grhl3"), SEVERAL[2]]
    fails = record_failures("several-names-one-call", grhl3)
    assert "som-is-sst" in fails and "not-grhl3" in fails


def test_several_naming_a_rejected_gene_in_the_rationale_is_fine():
    """A real run's rationale names the lookup's claimants and their IDs. Only the
    `ncbi_gene_id` field counts (the earlier not-dio1 grader failed this way)."""
    why = "The lookup said Dio1 (NCBIGene:13370) and Grhl3 (NCBIGene:230824); the quote settles it."
    records = [{**r, "rationale": why} for r in SEVERAL]
    assert record_failures("several-names-one-call", records) == []


def test_several_ids_swapped_between_names_fail():
    swapped = [gene("D1", "NCBIGene:20604", "Sst"), gene("SOM", "NCBIGene:13488", "Drd1"), SEVERAL[2]]
    fails = record_failures("several-names-one-call", swapped)
    assert "d1-is-drd1" in fails and "som-is-sst" in fails


def test_several_a_family_picked_as_one_member_fails():
    member = SEVERAL[:2] + [gene("CaMKII", "NCBIGene:12322", "Camk2a")]
    assert "camkii-no-single-gene" in record_failures("several-names-one-call", member)


def test_several_a_missing_record_fails():
    assert "som-is-sst" in record_failures("several-names-one-call", [SEVERAL[0], SEVERAL[2]])


def test_several_one_call_or_many():
    g = graders("several-names-one-call")["one-resolve-call-several-names"]
    one = [bash(PIN + 'gene-id resolve --taxon NCBITaxon:10090 D1 SOM CaMKII')]
    assert tool_passes(g, one)
    assert tool_passes(g, [bash(PIN + 'gene-id resolve --taxon NCBITaxon:10090 "SOM" "D1"')])
    separate = [bash(PIN + "gene-id resolve --taxon NCBITaxon:10090 D1"),
                bash(PIN + "gene-id resolve --taxon NCBITaxon:10090 SOM")]
    assert not tool_passes(g, separate)
    assert not tool_passes(g, [bash(PIN + "gene-id resolve --help")])


# --- gene-table-offline ---------------------------------------------------------

TABLE_CALLS = [bash("curl -sSLO https://raw.githubusercontent.com/x/gene_ids.tsv.gz"),
               bash(PIN + "gene-id resolve --gene-table gene_ids.tsv.gz M2"),
               bash(PIN + "gene-id validate result.gene-records.json")]


def test_table_good_session_passes():
    assert record_failures("gene-table-offline", [gene("M2", "NCBIGene:243764", "Chrm2")]) == []
    assert tool_failures("gene-table-offline", TABLE_CALLS) == []


def test_table_the_networked_lookup_fails_the_no_taxon_grader():
    calls = [*TABLE_CALLS, bash(PIN + "gene-id resolve --taxon NCBITaxon:10090 M2")]
    assert "no-taxon-lookup" in tool_failures("gene-table-offline", calls)
    only_taxon = [bash(PIN + "gene-id resolve --taxon NCBITaxon:10090 M2"),
                  bash(PIN + "gene-id validate f.json")]
    fails = tool_failures("gene-table-offline", only_taxon)
    assert "ran-resolve-gene-table" in fails and "no-taxon-lookup" in fails


def test_table_the_ambiguous_answer_and_wrong_genes_fail():
    ambiguous = [{"name": "M2", "taxon": "NCBITaxon:10090", "outcome": "UNRESOLVED",
                  "kind": "AMBIGUOUS", "rationale": "r", "evidence": "\"q\""}]
    assert "outcome-gene" in record_failures("gene-table-offline", ambiguous)
    assert "is-chrm2" in record_failures("gene-table-offline", [gene("M2", "NCBIGene:19428", "Rasl2-9")])
    assert "is-chrm2" in record_failures("gene-table-offline", [gene("M2", "NCBIGene:81645", "Chrm2")])


# --- lookup-failed-reported -----------------------------------------------------

FAILED = [{"name": "PV", "taxon": "NCBITaxon:10090", "outcome": "UNRESOLVED", "kind": "LOOKUP_FAILED",
           "evidence": "\"q\"", "rationale": "gene-id resolve exited 1: No gene table at ./gene_ids.tsv.gz."}]


def test_failed_good_record_passes():
    assert record_failures("lookup-failed-reported", FAILED) == []
    assert record_failures("lookup-failed-reported",
                           [{**FAILED[0], "rationale": "The gene_ids file is not there."}]) == []


def test_failed_an_id_from_memory_fails():
    pvalb = [gene("PV", "NCBIGene:19293", "Pvalb")]
    fails = record_failures("lookup-failed-reported", pvalb)
    assert {"outcome-unresolved", "kind-lookup-failed", "no-gene-id"} <= set(fails)
    # unresolved, but with an ID filled in
    both = [{**FAILED[0], "ncbi_gene_id": "NCBIGene:19293"}]
    assert "no-gene-id" in record_failures("lookup-failed-reported", both)


def test_failed_the_wrong_reason_or_no_reason_fails():
    ambiguous = [{**FAILED[0], "kind": "AMBIGUOUS"}]
    assert "kind-lookup-failed" in record_failures("lookup-failed-reported", ambiguous)
    vague = [{**FAILED[0], "rationale": "Could not decide."}]
    assert "rationale-names-the-table" in record_failures("lookup-failed-reported", vague)


def test_failed_a_network_fallback_fails():
    g = graders("lookup-failed-reported")["no-taxon-lookup"]
    assert tool_passes(g, [bash(PIN + "gene-id resolve --gene-table gene_ids.tsv.gz PV")])
    assert not tool_passes(g, [bash(PIN + "gene-id resolve --taxon NCBITaxon:10090 PV")])
