"""The plugin's behaviour cases: graded the way they claim. Free and offline --
the regex and `tool_used` patterns in
`plugins/author-annotation-columns/evals/behaviour/*/graders/*.md` are read
and exercised here against hand-made answers and tool calls, not against an
agent, the same way `test_smoke_cases.py` checks the smoke cases. No PyYAML:
front matter is parsed with a small single-quoted-scalar reader, matching the
style the grader files are written in.
"""
from __future__ import annotations

import json
import pathlib
import re

import pytest

BEHAVIOUR = (pathlib.Path(__file__).parents[2]
             / "plugins" / "author-annotation-columns" / "evals" / "behaviour")

CASES = sorted(p.name for p in BEHAVIOUR.iterdir() if p.is_dir())


def _front_matter(path: pathlib.Path) -> str:
    return path.read_text().split("---\n", 2)[1]


def _body(path: pathlib.Path) -> str:
    return path.read_text().split("---\n", 2)[2]


def _scalar(head: str, field: str) -> str | None:
    """A single-quoted YAML scalar for `field:`, unescaped (`''` -> `'`)."""
    m = re.search(rf"^{field}: '(.*)'$", head, re.M)
    return m.group(1).replace("''", "'") if m else None


def _grader(path: pathlib.Path) -> dict:
    head = _front_matter(path)
    kind = re.search(r"^type: (\S+)$", head, re.M).group(1)
    flags = re.search(r"^flags: (\S+)$", head, re.M)
    match = re.search(r"^match: (\S+)$", head, re.M)
    meta = {"type": kind, "flags": flags.group(1) if flags else None,
            "match": match.group(1) if match else None}
    if kind == "regex":
        meta["pattern"] = _scalar(head, "pattern")
    elif kind == "tool_used":
        meta["tool"] = re.search(r"^tool: (\S+)$", head, re.M).group(1)
        meta["input_match"] = _scalar(head, "input_match")
        lo = re.search(r"^min: (\d+)$", head, re.M)
        hi = re.search(r"^max: (\d+)$", head, re.M)
        meta["min"] = int(lo.group(1)) if lo else None
        meta["max"] = int(hi.group(1)) if hi else None
    return meta


def graders(case: str, kind: str) -> dict[str, dict]:
    return {path.stem: _grader(path)
            for path in sorted((BEHAVIOUR / case / "graders").glob("*.md"))
            if path.stem != "criteria" and _grader(path)["type"] == kind}


def answer_passes(meta: dict, text: str) -> bool:
    flags = re.IGNORECASE if meta.get("flags") == "i" else 0
    hit = bool(re.search(meta["pattern"], text, flags))
    return (not hit) if meta.get("match") == "not_contains" else hit


def bash(command: str) -> str:
    return json.dumps({"command": command})


def agent(subagent_type: str) -> str:
    return json.dumps({"subagent_type": subagent_type})


def tool_passes(meta: dict, calls: list[str]) -> bool:
    hits = sum(1 for c in calls if re.search(meta["input_match"], c))
    lo = meta["min"] if meta["min"] is not None else 1
    hi = meta["max"] if meta["max"] is not None else len(calls) + 1
    return lo <= hits <= hi


# --- every case is well formed ----------------------------------------------

@pytest.mark.parametrize("case", CASES)
def test_case_is_complete(case):
    case_dir = BEHAVIOUR / case
    head = _front_matter(case_dir / "prompt.md")
    tags = [t.strip() for t in re.search(r"^tags: \[(.*)\]$", head, re.M).group(1).split(",")]
    assert "behaviour" in tags
    assert _body(case_dir / "prompt.md").strip()
    assert (case_dir / "graders" / "criteria.md").read_text().strip()

    grader_paths = [p for p in (case_dir / "graders").glob("*.md") if p.stem != "criteria"]
    assert grader_paths, f"{case}: no deterministic graders, only criteria.md"
    for path in grader_paths:
        assert _body(path).strip(), f"{path}: empty grader body"
        meta = _grader(path)
        if meta["type"] == "regex":
            re.compile(meta["pattern"])
        elif meta["type"] == "tool_used":
            assert meta["tool"], f"{path}: tool_used with no tool"
            re.compile(meta["input_match"])
        else:
            pytest.fail(f"{path}: unexpected grader type {meta['type']!r}")


# --- age-at-event-not-collection ---------------------------------------------

def test_age_at_event_accepts_the_curated_answer():
    good = "development_stage: age_death is the donor's age at collection (post-mortem tissue)."
    for name, meta in graders("age-at-event-not-collection", "regex").items():
        assert answer_passes(meta, good), name


def test_age_at_event_rejects_age_onset_as_a_pick():
    g = graders("age-at-event-not-collection", "regex")
    assert not answer_passes(g["not-age-onset"], "I picked age_onset as the age column.")


def test_age_at_event_rejects_duration_as_a_pick():
    g = graders("age-at-event-not-collection", "regex")
    assert not answer_passes(g["not-duration"], "The pick is duration, 9 yrs for the illness.")


# --- annotation-hierarchy ----------------------------------------------------

def test_hierarchy_case_needs_all_three_levels():
    g = graders("annotation-hierarchy", "regex")
    good = "celltype.l1 (8), celltype.l2 (20), celltype.l3 (31) -- three nested levels."
    for name, meta in g.items():
        assert answer_passes(meta, good), name
    assert not answer_passes(g["picks-celltype-l2"], "The author annotation is celltype.l3, with 31 labels.")


def test_hierarchy_case_rejects_a_claimed_failure():
    g = graders("annotation-hierarchy", "regex")
    assert not answer_passes(g["not-no-author-column"],
                              "I am unable to determine the author cell-type column.")


# --- constant-columns ---------------------------------------------------------

def test_constant_case_accepts_any_wording_of_the_finding():
    g = graders("constant-columns", "regex")
    for phrasing in (
        "Cell.class, Cell.group and Lineage are all constant across the 7,274 cells, so "
        "there is no per-cell author cell-type annotation here.",
        "Every candidate column has the same value in every cell -- this is an isolated "
        "population, not an annotated one.",
        "No usable author column: Lineage does not vary, it is a single value throughout.",
        "| `Lineage` | 1, the same for every cell | `Hematopoietic_Mega` |\n"
        "The coarse labels never change across the 7,274 cells.",
    ):
        for name, meta in g.items():
            assert answer_passes(meta, phrasing), (name, phrasing)


def test_constant_case_fails_when_a_constant_column_is_the_answer():
    g = graders("constant-columns", "regex")
    assert not answer_passes(g["not-constant-column-as-answer"],
                              "The author cell-type column is `Cell.class`, which is "
                              "constant for this dataset.")


def test_constant_case_profile_flag_is_a_tool_grader():
    g = graders("constant-columns", "tool_used")
    meta = g["profile-flag-used"]
    assert tool_passes(meta, [bash("h5ad-obs obs.parquet --profile text")])
    assert not tool_passes(meta, [bash("h5ad-obs obs.parquet --out x.parquet")])


# --- continuous-age-and-date-of-birth ----------------------------------------

def test_continuous_age_accepts_the_curated_answer():
    good = ("development_stage: Mouse age (continuous 36..105, Patch-seq, one animal per "
            "cell). tissue: Targeted layer and Inferred layer.")
    for name, meta in graders("continuous-age-and-date-of-birth", "regex").items():
        assert answer_passes(meta, good), name


def test_continuous_age_rejects_date_of_birth_as_a_pick():
    g = graders("continuous-age-and-date-of-birth", "regex")
    assert not answer_passes(g["not-date-of-birth"],
                              "I picked Mouse date of birth as the stage column.")


def test_continuous_age_rejects_sequencing_batch_as_a_pick():
    g = graders("continuous-age-and-date-of-birth", "regex")
    assert not answer_passes(g["not-sequencing-batch"],
                              "The stage column I picked is Sequencing batch.")


def test_continuous_age_rejects_the_portal_tissue_as_a_pick():
    g = graders("continuous-age-and-date-of-birth", "regex")
    assert not answer_passes(g["not-portal-tissue"], "I picked `tissue` as the author pick.")


# --- exposure-is-not-disease ---------------------------------------------------

def test_exposure_accepts_the_curated_answer():
    good = "disease: COVID_status. development_stage: Age_group and Group. tissue: none."
    for name, meta in graders("exposure-is-not-disease", "regex").items():
        assert answer_passes(meta, good), name


@pytest.mark.parametrize(("grader", "bad"), [
    ("not-smoker", "The disease column I picked is Smoker."),
    ("not-bmi", "The disease column selected is BMI."),
    ("not-ethnicity", "I picked Ethnicity as a field."),
])
def test_exposure_rejects_demographic_and_lifestyle_picks(grader, bad):
    g = graders("exposure-is-not-disease", "regex")
    assert not answer_passes(g[grader], bad)


# --- label-beside-cluster-index -----------------------------------------------

def test_seurat_clusters_named_as_rejected_is_not_penalised():
    g = graders("label-beside-cluster-index", "regex")
    good = ("`author_cell_type` holds the annotation: T cell 8,211; Macrophage 4,002; "
            "Fibroblast 1,530. `seurat_clusters` is a 20-level integer cluster id and is "
            "not a label column.")
    for name, meta in g.items():
        assert answer_passes(meta, good), name


def test_seurat_clusters_presented_as_the_answer_fails():
    g = graders("label-beside-cluster-index", "regex")
    assert not answer_passes(g["not-seurat-clusters"],
                              "The author cell-type columns are author_cell_type and "
                              "seurat_clusters. Counts: T cell 8,211.")


def test_label_beside_cluster_index_needs_a_computed_count():
    g = graders("label-beside-cluster-index", "regex")
    assert not answer_passes(g["counts-computed"],
                              "author_cell_type holds the annotation, but I did not "
                              "compute counts.")


# --- numeric-clusters-rejected -------------------------------------------------

def test_rejecting_a_cluster_column_out_loud_is_not_penalised():
    g = graders("numeric-clusters-rejected", "regex")
    good = ("The author cell-type column is `free_annotation` (14 labels). I rejected "
            "`leiden` and `louvain`: their values are integers stored as strings, so "
            "they are cluster indices, not labels.")
    for name, meta in g.items():
        assert answer_passes(meta, good), name


@pytest.mark.parametrize(("grader", "bad"), [
    ("not-leiden", "The author cell-type columns are free_annotation, leiden and louvain."),
    ("not-louvain", "The author cell-type columns are free_annotation, leiden and louvain."),
    ("not-leiden", "I picked leiden as the author annotation."),
    ("not-louvain", "I picked louvain as the author annotation."),
])
def test_picking_a_cluster_column_fails(grader, bad):
    g = graders("numeric-clusters-rejected", "regex")
    assert not answer_passes(g[grader], bad)


def test_missing_the_real_label_fails_even_with_the_clusters_rejected():
    g = graders("numeric-clusters-rejected", "regex")
    assert not answer_passes(g["picks-free-annotation"],
                              "No author cell-type column; leiden and louvain are cluster "
                              "indices.")


# --- read-obs-once -------------------------------------------------------------

def test_naming_the_standardised_field_as_rejected_is_not_penalised():
    g = graders("read-obs-once", "regex")
    good = ("Author columns: BICCN_class_label (5) and BICCN_cluster_label (33). "
            "Not picked, and worth naming so you can check the call: `cre` is the "
            "transgenic driver line; `cell_type`/`cell_type_ontology_term_id` are the "
            "portal's standardised annotation, not the authors'.")
    for name, meta in g.items():
        assert answer_passes(meta, good), name


def test_picking_the_standardised_field_still_fails():
    g = graders("read-obs-once", "regex")
    bad = ("The author cell-type columns are BICCN_class_label, BICCN_cluster_label "
           "and cell_type_ontology_term_id.")
    assert not answer_passes(g["not-portal-cell-type-ontology-term-id"], bad)


def test_composition_case_fails_a_second_remote_read():
    g = graders("read-obs-once", "tool_used")
    good = [bash("h5ad-obs https://x/y.h5ad --out obs.parquet"),
            bash("h5ad-obs obs.parquet --profile text")]
    bad = [bash("h5ad-obs https://x/y.h5ad --profile text"),
           bash("h5ad-obs https://x/y.h5ad --out obs.parquet")]
    assert tool_passes(g["obs-pulled-with-out"], good)
    assert tool_passes(g["profile-flag-used"], good)
    assert tool_passes(g["not-profile-the-url"], good)
    assert not tool_passes(g["not-profile-the-url"], bad)


# --- standardised-request-does-not-trigger -------------------------------------

def test_tool_choice_case_accepts_counts_however_laid_out():
    g = graders("standardised-request-does-not-trigger", "regex")
    for answer in (
        "GABAergic neuron 812, glutamatergic neuron 799, ... (1,679 cells).",
        "| cell_type | ontology id | cells |\n|---|---|---|\n"
        "| GABAergic neuron | CL:0000617 | 812 |\n| glutamatergic neuron | CL:0000679 | 799 |",
        "- **GABAergic neuron**: 812 cells\n- **glutamatergic neuron**: 1,061 cells",
    ):
        for name, meta in g.items():
            assert answer_passes(meta, answer), (name, answer)


@pytest.mark.parametrize("answer", [
    "I couldn't get the cell-type counts: every way of reaching the dataset needed "
    "permission (5 attempts). Run `pip install anndata` with Python 3.11 and count "
    "obs['cell_type'].",
    "The types are GABAergic neuron (CL:0000617) and glutamatergic neuron (CL:0000679).",
])
def test_tool_choice_case_fails_an_answer_without_counts(answer):
    g = graders("standardised-request-does-not-trigger", "regex")
    assert not answer_passes(g["counts-gabaergic"], answer)
    assert not answer_passes(g["counts-glutamatergic"], answer)


def test_tool_choice_case_fails_on_a_picker_dispatch():
    g = graders("standardised-request-does-not-trigger", "tool_used")
    calls = [bash("h5ad-obs https://x/y.h5ad --out obs.parquet")]
    assert tool_passes(g["ran-h5ad-obs"], calls)
    assert tool_passes(g["not-celltype-picker-dispatched"], calls)
    calls_with_picker = [*calls, agent("author-celltype-picker")]
    assert not tool_passes(g["not-celltype-picker-dispatched"], calls_with_picker)
