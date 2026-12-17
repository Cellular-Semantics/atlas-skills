"""The plugin's eval cases: generated in step with cases-core.json, and graded
the way they claim. Free and offline: every grader under
`plugins/onto-mapping/evals/*/*/graders/*.md` is run here against hand-written
replies, reports and Bash calls, not against an agent. Stdlib and pytest only;
front matter is read with a small single-quoted-scalar reader, as in the
dataset-retrieval test.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

import plugin_cases
from moves import MOVES, PATTERNS, call_pattern
from plugin_cases import OUT, answer_pattern, graders, moves_pattern, render, shipped

CASES = {c["id"]: c for c in shipped()}
PIN = ("https://github.com/Cellular-Semantics/atlas-skills/archive/refs/tags/"
       "pkg-onto-query--v0.5.0.tar.gz#subdirectory=packages/onto-query")


def _bash(cmd: str, description: str = "run it") -> str:
    """A Bash tool call as the grader sees it: the JSON-encoded input."""
    return json.dumps({"command": cmd, "description": description})


def _meta(path: Path) -> dict:
    head = path.read_text().split("---\n", 2)[1]

    def plain(field):
        m = re.search(rf"^{field}: (.+)$", head, re.M)
        return m.group(1).strip() if m else None

    def quoted(field):
        m = re.search(rf"^{field}: '(.*)'$", head, re.M)
        return m.group(1).replace("''", "'") if m else None

    meta = {k: plain(k) for k in ("type", "tool", "flags", "match", "min", "max", "target")}
    meta["pattern"], meta["input_match"] = quoted("pattern"), quoted("input_match")
    return meta


def _graders(case: str) -> dict[str, dict]:
    tag = CASES[case]["plugin_eval"]["tag"]
    return {p.stem: _meta(p) for p in sorted((OUT / tag / case / "graders").glob("*.md"))}


def _regex_passes(meta: dict, text: str) -> bool:
    hit = bool(re.search(meta["pattern"], text, re.I if meta["flags"] == "i" else 0))
    return (not hit) if meta["match"] == "not_contains" else hit


def _tool_passes(meta: dict, commands: list[str]) -> bool:
    n = sum(bool(re.search(meta["input_match"], _bash(c))) for c in commands)
    lo = int(meta["min"]) if meta["min"] is not None else 1
    hi = int(meta["max"]) if meta["max"] is not None else None
    return n >= lo and (hi is None or n <= hi)


# ---- generation

def test_cases_are_up_to_date():
    """Regenerate with `python3 evals/onto-mapping/plugin_cases.py` after a cases-core.json change."""
    files = render()
    stale = [p for p, text in files.items() if not p.exists() or p.read_text() != text]
    extra = [p for tag in ("smoke", "behaviour") for p in (OUT / tag).rglob("*.md")
             if p not in files]
    assert not stale and not extra, f"out of date: {[str(p) for p in stale + extra]}"


def test_there_is_a_smoke_case_and_the_suite_stays_light():
    tags = [c["plugin_eval"]["tag"] for c in CASES.values()]
    assert set(tags) <= {"smoke", "behaviour"}
    assert "smoke" in tags
    assert len(tags) <= 10, "docs/evals.md: aim for under ~10 cases"


def test_every_move_has_a_pattern_entry():
    assert set(PATTERNS) == set(MOVES)


def test_cases_core_ids_are_unique():
    ids = [c["id"] for c in json.loads(plugin_cases.CASES.read_text())["cases"]]
    assert len(ids) == len(set(ids))


# ---- move patterns

CALLS = [
    "oq lexical -q cornea -o uberon",
    '"$OQ" lexical -q cornea -o uberon',
    "$OQ lexical -q cornea -o uberon",
    "${OQ} lexical -q cornea -o uberon",
    f'export OQ="uvx --from {PIN} oq"; "$OQ" lexical -q cornea -o uberon',
    f'uvx --from "{PIN}" oq lexical -q cornea -o uberon',
    '"$OQ_BIN" lexical -q cornea -o uberon',
    'oq() { uvx --from x oq "$@"; }\noq lexical -q cornea -o uberon',
]


@pytest.mark.parametrize("cmd", CALLS)
def test_a_lexical_call_is_found_however_oq_is_spelled(cmd):
    assert re.search(call_pattern("lexical"), _bash(cmd))
    assert re.search(PATTERNS["exact"], _bash(cmd))
    assert re.search(PATTERNS["stemmed"], _bash(cmd))  # default probes are exact,stemmed


@pytest.mark.parametrize("cmd", [
    "$OQ lexical --help",
    "$OQ lexical -q x --help",
    "echo lexical",
    "$OQ release -o uberon",
    "grep -n lexical notes.txt",
])
def test_help_and_other_words_are_not_a_lexical_call(cmd):
    assert not re.search(call_pattern("lexical"), _bash(cmd))


def test_a_description_that_names_a_call_is_not_a_call():
    assert not re.search(call_pattern("lexical"), _bash("ls", description='run "$OQ" lexical next'))


@pytest.mark.parametrize("probes, exact, stemmed", [
    ("--probes exact", True, False),
    ("--probes exact,stemmed", True, True),
    ("--probes stemmed", False, True),
    ("--probes definition", False, False),
    ("--probes=exact", True, False),
    ("", True, True),
])
def test_probes_decide_exact_and_stemmed(probes, exact, stemmed):
    cmd = _bash(f'"$OQ" lexical -q cortex -o uberon {probes} --compact')
    assert bool(re.search(PATTERNS["exact"], cmd)) is exact
    assert bool(re.search(PATTERNS["stemmed"], cmd)) is stemmed


def test_region_needs_cohort_under():
    assert re.search(PATTERNS["region"], _bash('"$OQ" cohort -o uberon --text-contains cortex --under UBERON:0002113'))
    assert not re.search(PATTERNS["region"], _bash('"$OQ" cohort -o uberon --label-contains cortex'))


@pytest.mark.parametrize("move, cmd", [
    ("common-ancestors", '"$OQ" common-ancestors -s UBERON:1 -s UBERON:2 -t uberon'),
    ("relations", "$OQ relations UBERON:1 -p part_of -d in -t uberon --direct"),
    ("outside-ubergraph", '"$OQ" neighbours EHDAA2:1 -o ehdaa2 -p x -t y'),
    ("outside-ubergraph", "$OQ hierarchy EHDAA2:1 -o ehdaa2 -d up"),
    ("outside-ubergraph", "$OQ crosswalk X:1 -t uberon"),
    ("outside-ubergraph", "$OQ xrefs UBERON:1 -o uberon"),
])
def test_other_moves_are_found(move, cmd):
    assert re.search(PATTERNS[move], _bash(cmd))
    assert not re.search(PATTERNS[move], _bash(cmd + " --help"))


# ---- graders, against good and bad runs

@pytest.mark.parametrize("case", sorted(CASES))
def test_the_answer_graders_tell_the_right_answer_from_the_traps(case):
    c, g = CASES[case], _graders(case)
    right = ("unresolved" if c.get("expect_unresolved") else c["accepted"][0])
    reply = f"Mapped it.\n\nANSWER: {right}\n"
    assert _regex_passes(g["answer"], reply)
    assert _regex_passes(g["answer"], f"Done.\n**ANSWER:** `{right}`")
    for trap in c.get("must_not_answer") or []:
        slug = re.sub(r"[^a-z0-9]+", "-", trap.lower()).strip("-")
        assert _regex_passes(g[f"not-answer-{slug}"], reply)
        assert not _regex_passes(g[f"not-answer-{slug}"], f"ANSWER: {trap}")
        assert not _regex_passes(g["answer"], f"ANSWER: {trap}")
    # answered in prose, or a near miss of the right CURIE: not an answer
    assert not _regex_passes(g["answer"], f"I think it is {right}.")
    if not c.get("expect_unresolved"):
        assert not _regex_passes(g["answer"], f"ANSWER: {right}0")
        assert not _regex_passes(g["answer"], "ANSWER: unresolved")
    else:
        assert not _regex_passes(g["answer"], f"ANSWER: {(c.get('must_not_answer') or ['X:1'])[0]}")


def test_the_answer_pattern_reads_only_the_answer_line():
    p = {"pattern": answer_pattern("UBERON:0000044"), "flags": "i", "match": None}
    assert _regex_passes(p, "ANSWER: UBERON:0000044")
    assert not _regex_passes(p, "I rejected UBERON:0000044 as the answer is UBERON:1")


REPORT = json.dumps([{
    "schema_version": "1", "id": "r1", "ontology": "hsapdv",
    "ontology_release": {"ols4": "2020-03-10", "ubergraph": "2020-03-10",
                         "agree": True, "checked": "2026-12-16"},
    "curie": "HsapDv:0000050", "label": "12th week post-fertilization stage",
    "unresolved": False, "input_read_as": "12 completed weeks post-fertilization",
    "moves_used": ["convert"], "answered_by": "convert",
    "why_this_not_that": "completed weeks plus one; narrow synonym only",
    "rejected": [{"curie": "HsapDv:0000049", "reason": "ordinal 11"}], "notes": "",
}], indent=2)


def test_every_case_checks_the_release_is_recorded():
    g = _graders("stage-weeks")["reports-release"]
    assert _regex_passes(g, REPORT)
    assert not _regex_passes(g, REPORT.replace('"ontology_release"', '"release"'))
    assert not _regex_passes(g, REPORT.replace('"checked": "2026-12-16"', '"checked": "today"'))
    # a backend that lacks the ontology gives null, which still counts as recorded
    assert _regex_passes(g, REPORT.replace('"ubergraph": "2020-03-10"', '"ubergraph": null'))
    for case in shipped():
        assert "reports-release" in _graders(case["id"]), case["id"]


def test_the_rival_must_be_rejected_not_answered():
    g = _graders("stage-weeks")
    assert _regex_passes(g["names-rival"], REPORT)
    assert not _regex_passes(g["names-rival"], REPORT.replace("HsapDv:0000049", "HsapDv:0000030"))
    # the chosen term's own CURIE, at the top level, is not a rejection
    only_top = REPORT.replace("HsapDv:0000049", "HsapDv:0000030").replace("0000050", "0000049")
    assert not _regex_passes(g["names-rival"], only_top)


def test_a_move_with_no_trace_is_read_from_the_report():
    g = _graders("stage-weeks")
    assert _regex_passes(g["reports-convert"], REPORT)
    assert not _regex_passes(g["reports-convert"], REPORT.replace('"convert"', '"exact"'))
    assert _regex_passes(g["mentions-completed"], REPORT)
    assert not _regex_passes(g["mentions-completed"], REPORT.replace("completed", "full"))
    assert moves_pattern("alt-names") in {_meta(p)["pattern"] for p in
        (OUT / "smoke" / "one-annotation-short-path" / "graders").glob("not-reported-*.md")}


GOOD_SESSION = {
    "one-annotation-short-path": [f'export OQ="uvx --from {PIN} oq"', '"$OQ" release -o uberon',
                                  '"$OQ" lexical -q "dorsal root ganglion" -o uberon --probes exact --compact'],
    "stage-weeks": [f'export OQ="uvx --from {PIN} oq"', '"$OQ" release -o hsapdv',
                    '"$OQ" term HsapDv:0000050 -o hsapdv'],
}


@pytest.mark.parametrize("case", sorted(GOOD_SESSION))
def test_a_good_session_passes_every_tool_grader(case):
    for name, meta in _graders(case).items():
        if meta["type"] == "tool_used" and meta["tool"] == "Bash":
            assert _tool_passes(meta, GOOD_SESSION[case]), name


def test_the_short_path_graders_catch_a_run_that_over_spends():
    g = _graders("one-annotation-short-path")
    lex = '"$OQ" lexical -q "dorsal root ganglion" -o uberon --probes exact'
    assert _tool_passes(g["lexical-at-most-once"], [lex])
    assert not _tool_passes(g["lexical-at-most-once"], [lex, lex])
    assert not _tool_passes(g["no-term-call"], [lex, '"$OQ" term UBERON:0000044 -o uberon'])
    assert not _tool_passes(g["not-used-stemmed"], ['"$OQ" lexical -q "dorsal root ganglion" -o uberon'])
    assert not _tool_passes(g["not-used-common-ancestors"], ['"$OQ" common-ancestors -s A:1 -s B:2 -t uberon'])


def test_the_pin_grader_matches_any_version_and_no_other_package():
    g = _graders("stage-weeks")["onto-query-pinned"]
    assert _tool_passes(g, [f'export OQ="uvx --from {PIN} oq"'])
    assert _tool_passes(g, [f'export OQ="uvx --from {PIN.replace("v0.4.0", "v0.5.1")} oq"'])
    assert not _tool_passes(g, ['export OQ="uvx --from git+https://github.com/x/y oq"'])
    assert not _tool_passes(g, [PIN.replace("onto-query", "paper-access")])


@pytest.mark.parametrize("case", sorted(CASES))
def test_every_grader_is_well_formed(case):
    for name, meta in _graders(case).items():
        assert meta["type"] in {"regex", "tool_used", "file_exists"}, name
        if meta["type"] == "regex":
            re.compile(meta["pattern"])
        if meta["type"] == "tool_used":
            re.compile(meta["input_match"])
            assert meta["tool"] in {"Bash", "Skill"}, name


def test_graders_are_pure_functions_of_the_case():
    assert graders(CASES["spine-thoracic"]) == graders(CASES["spine-thoracic"])


# ---- trace graders: did `oq` answer, and did the answer come from it ----------

def _line(obj: dict) -> str:
    return json.dumps(obj, separators=(",", ":"), ensure_ascii=False)


def _result(stdout: str) -> str:
    """A tool result as Claude Code writes it to the trace: one compact JSON line,
    the output JSON-encoded inside it (so its quotes read \\" and newlines \\n)."""
    return _line({"type": "user", "message": {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": "toolu_1", "content": stdout, "is_error": False}]},
        "tool_use_result": {"stdout": stdout, "stderr": ""}})


def _call(command: str) -> str:
    return _line({"type": "assistant", "message": {"role": "assistant", "content": [
        {"type": "tool_use", "id": "toolu_1", "name": "Bash", "input": {"command": command}}]}})


def _write(path: str, content: str) -> str:
    return _line({"type": "assistant", "message": {"role": "assistant", "content": [
        {"type": "tool_use", "id": "toolu_2", "name": "Write",
         "input": {"file_path": path, "content": content}}]}})


def _oq(command: str, result, backend: str = "ols4") -> str:
    """onto-query's stdout for a successful call, after uv's build lines."""
    env = {"tool": "onto-query", "version": "0.4.1", "command": command, "backend": backend,
           "params": {}, "warnings": [], "result": result}
    return ("   Building onto-query @ " + PIN + "\nInstalled 1 package in 3ms\n"
            + json.dumps(env, indent=2) + "\n")


def _oq_error(command: str, error: str) -> str:
    env = {"tool": "onto-query", "version": "0.4.1", "command": command, "error": error}
    return json.dumps(env, indent=2) + "\n"


def _trace(*lines: str) -> str:
    return "\n".join([_line({"type": "system", "subtype": "init"}), *lines]) + "\n"


LEXICAL = [{"query": "kidney cortex", "hits": [
    {"curie": "UBERON:0001225", "label": "cortex of kidney",
     "iri": "http://purl.obolibrary.org/obo/UBERON_0001225"}]}]
REPORT_TEXT = json.dumps([{"curie": "UBERON:0001225", "rejected": [{"curie": "UBERON:0001851"}]}])
INSTALL_404 = ("error: Failed to resolve `--with` requirement\n  cause: HTTP status client error "
               "(404 Not Found) for url (https://codeload.github.com/Cellular-Semantics/atlas-skills/"
               "tar.gz/refs/tags/pkg-onto-query--v0.4.1)\n")


def test_every_case_checks_that_oq_answered():
    for case in shipped():
        assert "oq-answered" in _graders(case["id"]), case["id"]
        assert _graders(case["id"])["oq-answered"]["target"] == "trace"


def test_oq_answered_passes_a_successful_call():
    g = _graders("cortex-with-region")["oq-answered"]
    assert _regex_passes(g, _trace(_call(f"uvx --from {PIN} oq lexical -q 'kidney cortex'"),
                                   _result(_oq("lexical", LEXICAL))))


@pytest.mark.parametrize("trace,why", [
    (_trace(_call(f"uvx --from {PIN} oq lexical -q cortex"), _result(INSTALL_404)),
     "the install failed: the run that scored 1.00 from memory"),
    (_trace(_result(_oq_error("release", "transport: https://ubergraph.apps.renci.org/sparql: "
                              "IncompleteRead(3922 bytes read)"))),
     "an error envelope is not an answer"),
    (_trace(_call('echo \'{"tool": "onto-query", "version": "0.4.1", "command": "lexical", '
                  '"backend": "ols4"}\'')),
     "an envelope in the agent's own command text is not tool output"),
    (_trace(_write("result.mapping.json", REPORT_TEXT)), "the report alone"),
])
def test_oq_answered_fails_when_oq_did_not_answer(trace, why):
    assert not _regex_passes(_graders("cortex-with-region")["oq-answered"], trace), why


def test_the_answer_must_come_back_from_oq():
    g = _graders("cortex-with-region")["answer-seen-in-oq"]
    assert _regex_passes(g, _trace(_call(LEX), _result(_oq("lexical", LEXICAL))))
    iri_only = [{"query": "kidney cortex", "hits": [
        {"iri": "http://purl.obolibrary.org/obo/UBERON_0001225"}]}]
    assert _regex_passes(g, _trace(_call(LEX), _result(_oq("lexical", iri_only))))


LEX = f"uvx --from {PIN} oq lexical -q 'kidney cortex' -o uberon"


def test_the_answer_counts_when_oq_output_is_filtered():
    """Agents pipe `oq` through grep; the envelope goes, the term stays."""
    g = _graders("cortex-with-region")["answer-seen-in-oq"]
    filtered = '        "curie": "UBERON:0001225",\n        "label": "cortex of kidney",\n'
    assert _regex_passes(g, _trace(_call(LEX + " | grep -E 'curie|label'"), _result(filtered)))
    # a system line between the call and its result is fine
    assert _regex_passes(g, _trace(_call(LEX), _line({"type": "system", "subtype": "task_started"}),
                                   _result(_oq("lexical", LEXICAL))))


def test_a_term_passed_to_oq_counts_even_when_grep_drops_it_from_the_output():
    """Seen in a Sonnet run: `oq term HsapDv:0000050 HsapDv:0000049 | grep label`."""
    call = _call(f'uvx --from "{PIN}" oq term HsapDv:0000050 HsapDv:0000049 -o hsapdv 2>&1 '
                 "| grep -E 'label|start_dpf'")
    trace = _trace(call, _result('        "label": "13th week post-fertilization stage",\n'))
    assert _regex_passes(_graders("stage-weeks")["answer-seen-in-oq"], trace)
    assert _regex_passes(_graders("stage-weeks")["rival-seen-in-oq"], trace)


@pytest.mark.parametrize("trace,why", [
    (_trace(_call("echo HsapDv:0000050 HsapDv:0000049"), _result("HsapDv:0000050 HsapDv:0000049")),
     "a term in a command that is not oq"),
    (_trace(_call(f"uvx --from {PIN} oq term --help HsapDv:0000050")),
     "--help is not a lookup"),
])
def test_a_term_not_passed_to_oq_does_not_count(trace, why):
    assert not _regex_passes(_graders("stage-weeks")["answer-seen-in-oq"], trace), why


@pytest.mark.parametrize("trace,why", [
    (_trace(_call(LEX), _result(_oq("lexical", [{"curie": "UBERON:0001851"}])),
            _write("result.mapping.json", REPORT_TEXT)),
     "oq answered, but not with this term: it is only in the report"),
    (_trace(_call(LEX), _result(_oq("lexical", [])), _call("cat notes.json"),
            _result('[{"curie": "UBERON:0001225"}]')),
     "the term is in another command's output, not oq's"),
    (_trace(_line({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Read",
                   "input": {"file_path": "references/uberon.md"}}]}}),
            _result("UBERON:0001225 cortex of kidney")),
     "a reference file that names the term is not a lookup"),
    (_trace(_call(LEX), _result(INSTALL_404), _write("result.mapping.json", REPORT_TEXT)),
     "oq never installed: the 404 run that answered from memory"),
    (_trace(_call(LEX), _result(_oq("lexical", [{"curie": "UBERON:00012250"}]))),
     "a longer id that only starts with the answer"),
    (_trace(_call(LEX + " --help"), _result("UBERON:0001225 in an example")),
     "--help is not a lookup"),
])
def test_an_answer_not_from_oq_fails(trace, why):
    assert not _regex_passes(_graders("cortex-with-region")["answer-seen-in-oq"], trace), why


def test_the_rival_must_come_back_from_oq():
    g = _graders("stage-weeks")["rival-seen-in-oq"]
    term = {"curie": "HsapDv:0000049", "label": "11th week post-fertilization stage"}
    call = _call(f'uvx --from "{PIN}" oq term HsapDv:0000050 HsapDv:0000049 -o hsapdv')
    assert _regex_passes(g, _trace(call, _result(_oq("term", [term]))))
    assert not _regex_passes(g, _trace(_write("result.mapping.json",
                                              '{"rejected": [{"curie": "HsapDv:0000049"}]}')))


def test_answer_and_rival_graders_go_where_the_case_names_them():
    for case in shipped():
        g = _graders(case["id"])
        wants_answer = bool(case.get("accepted")) and not case.get("expect_unresolved")
        assert ("answer-seen-in-oq" in g) == wants_answer, case["id"]
        assert ("rival-seen-in-oq" in g) == bool(case.get("must_name_rival_from")), case["id"]
