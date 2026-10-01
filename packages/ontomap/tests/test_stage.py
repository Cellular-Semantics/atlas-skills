"""Stage parsing, against the real vendored HsapDv table. No network."""

import pytest

from ontomap import stage


def test_carnegie_needs_no_conversion():
    for text in ("Carnegie stage 13", "CS13", "cs 13", "carnegie stage 013"):
        match = stage.parse(text)
        assert match.rule == "carnegie"
        assert match.term_name == "Carnegie stage 13"


def test_week_post_fertilization_resolves_by_day_window():
    match = stage.parse("13 pcw")
    assert match.term_name == "13th week post-fertilization stage"
    assert (match.dpf_start, match.dpf_end) == (84.0, 91.0)


def test_gestational_weeks_are_shifted_and_flagged():
    match = stage.parse("GW 15")
    assert match.term_name == "13th week post-fertilization stage"
    assert "gestational_shift_applied" in match.flags


def test_a_bare_number_has_no_scale_and_is_refused():
    # Sixty distinct values were once stranded because the unit lived in a
    # sibling column. Guessing a unit is worse than saying so.
    match = stage.parse("13")
    assert match.rule == "no_unit"
    assert match.term_id is None


def test_a_frame_is_not_a_unit():
    match = stage.parse("13", frame=stage.POST_FERTILIZATION)
    assert match.rule == "no_unit"


def test_unit_column_is_folded_in():
    match = stage.parse("13", unit="weeks")
    assert match.term_name == "13th week post-fertilization stage"


def test_several_stages_means_pooled_not_a_tie():
    match = stage.parse("8, 10, 12 pcw")
    assert match.rule == "multi_value"
    assert match.term_id is None
    assert "pooled" in match.flags


def test_postnatal_ages_are_named_as_such():
    assert stage.parse("3 months").rule == "postnatal"
    assert stage.parse("45 years").rule == "postnatal"


def test_carnegie_windows_are_closed_from_the_next_stage():
    # HsapDv gives Carnegie stage 12 a start_dpf and no end. Without closing it
    # no containment test can use it, and there are 23 such terms.
    table = stage.stage_table()
    assert table["HsapDv:0000019"]["end_dpf"] is not None
    assert table["HsapDv:0000019"].get("end_dpf_derived") is True


def test_early_embryo_days_reach_a_carnegie_term():
    # Carnegie terms are not in HsapDv's granular_stage subset -- all 23 are
    # flagged false -- so a subset-only filter threw away the only term that
    # could place day 20.
    match = stage.parse("20 dpf")
    assert match.term_name == "Carnegie stage 09"


def test_null_values_are_recorded_as_null_not_guessed():
    for text in ("", "NA", "unknown", "not reported"):
        assert stage.parse(text).rule == "null"


@pytest.mark.parametrize("day,expected", [(84.0, 2), (91.0, 2)])
def test_abutting_windows_report_both_terms(day, expected):
    # Windows abut rather than nest, so a boundary day genuinely matches two.
    covering = stage.terms_covering(day, day)
    weeks = [t for t in covering if "week post-fertilization" in (t["label"] or "")]
    assert len(weeks) == expected


def test_an_lmp_term_is_never_assigned_to_a_post_fertilization_value():
    """Everything is converted to days post-fertilization; LMP terms are not.

    "fourth LMP month stage" spans 77-105 dpf and so contains a 13-14 pcw
    range arithmetically, but it counts from the last menstrual period. Taking
    it would be the two-week frame error arriving by a new route.
    """
    match = stage.parse("13-14 pcw")
    assert match.term_id is None
    assert match.rule == "no_granular_term"
    # Still offered, because a gestational study may legitimately want one.
    assert any("LMP" in (c["label"] or "") for c in match.candidates)


def test_the_narrowest_covering_term_wins_for_a_single_week():
    match = stage.parse("16 pcw")
    assert match.term_name == "16th week post-fertilization stage"


def test_the_completed_weeks_convention_differs_from_the_ontology_by_one_week():
    """Both readings are defensible; they are not the same, and the gap is systematic.

    HsapDv defines the 17th-week term as "over 16 and under 17 weeks" with the
    window 112-119 dpf, so day 117 is the 17th week by definition *and* by
    annotation. CELLxGENE's curated value for day 117 in the fetal gene
    expression atlas is the 16th-week term -- completed weeks used as the
    ordinal. Evaluated over 112 samples, the default scored 0/109 against that
    gold and `completed_weeks` scored 112/112.
    """
    by_window = stage.parse("117 days")
    assert by_window.term_name == "17th week post-fertilization stage"

    by_convention = stage.parse("117 days", week_ordinal="completed_weeks")
    assert by_convention.term_name == "16th week post-fertilization stage"
    assert by_convention.rule == "completed_weeks"
    # The rationale has to say the assigned term's own window excludes the day.
    assert "does not contain" in by_convention.rationale


def test_on_an_exact_week_boundary_the_default_declines_and_the_convention_decides():
    """A day that is a multiple of seven sits in two abutting windows at once.

    The default refuses, which is right: the windows genuinely abut and
    nothing in the ontology breaks the tie. `completed_weeks` is a stated
    convention, so it can -- and that is the whole reason to have one.
    """
    for day in (77, 84, 112):
        assert stage.parse(f"{day} days").rule == "boundary_ambiguous"
        decided = stage.parse(f"{day} days", week_ordinal="completed_weeks")
        assert decided.term_id is not None
    # Day 112 is 16 completed weeks, so the 16th-week term (105-112).
    assert (
        stage.parse("112 days", week_ordinal="completed_weeks").term_name
        == "16th week post-fertilization stage"
    )


def test_an_author_string_that_is_a_stage_label_needs_no_parsing():
    """`child stage`, `fetal stage` and `late embryonic stage` are HsapDv labels.

    Stage mapping is numeric, but plenty of real values carry no number at all.
    Without a lexical path they reach the arithmetic, find nothing, and report
    `unmappable` -- which reads as "the ontology has no term for this" when the
    ontology has precisely that term. Found on the HDCA dev slice.
    """
    match = stage.parse("child stage")
    assert match.rule == "exact_stage_name"
    assert match.term_name == "child stage"
    # A whole-period label is the right term at the wrong resolution, and the
    # difference has to be visible rather than silently accepted.
    assert "not_per_sample_resolvable" in match.flags


def test_carnegie_keeps_its_own_rule_name_though_it_is_also_a_label():
    """Both paths reach the same term; `carnegie` is the one that means
    something when accuracy is reported per rule path."""
    assert stage.parse("Carnegie stage 13").rule == "carnegie"


def test_a_plural_carnegie_string_still_parses():
    # "Carnegie Stages 12" occurs in real worktables and fell through to the
    # no-unit branch against a singular-only pattern.
    assert stage.parse("Carnegie Stages 12").term_name == "Carnegie stage 12"


def test_the_same_value_written_twice_is_not_a_pooled_sample():
    match = stage.parse("10 PCW, 10 PCW")
    assert match.rule == "dpf_window"
    assert match.term_name == "10th week post-fertilization stage"


def test_a_span_of_carnegie_stages_is_pooled():
    """"Carnegie Stages 13~14" names two stages, so no single term applies.

    Only the first number is preceded by the word, so counting Carnegie
    matches finds one. Accepting the plural spelling without counting the
    numbers turned three correct refusals into confident wrong answers -- the
    exact trade this package exists to avoid.
    """
    for text in ("Carnegie Stages 13~14", "Carnegie Stages 15-16", "CS13-CS15"):
        match = stage.parse(text)
        assert match.term_id is None, text
        assert match.rule == "multi_value", text
