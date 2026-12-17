"""A pasted reference is searched by its parts, not whole (#77).

Europe PMC needs every query term to match, so a full reference with its
volume, issue and pages matches nothing. These pin what the parser finds in
each style people paste, and that a shorthand is left as it is.
"""

from __future__ import annotations

import pytest

from paper_access.citation import parse, queries

HAO_TITLE = "Integrated analysis of multimodal single-cell data"
HAO_PHRASE = 'TITLE:"Integrated analysis of multimodal single cell data"'

STYLES = {
    "vancouver": (
        "Hao Y, Hao S, Andersen-Nissen E, et al. Integrated analysis of multimodal "
        "single-cell data. Cell. 2021;184(13):3573-3587.e29."
    ),
    "vancouver with a doi": (
        "Hao Y, Hao S, Andersen-Nissen E, et al. Integrated analysis of multimodal "
        "single-cell data. Cell. 2021;184(13):3573-3587.e29. doi:10.1016/j.cell.2021.04.048"
    ),
    "apa": (
        "Hao, Y., Hao, S., Andersen-Nissen, E., Mauck, W. M., & Satija, R. (2021). "
        "Integrated analysis of multimodal single-cell data. Cell, 184(13), 3573\u20133587."
    ),
    "nature": (
        "Hao, Y. et al. Integrated analysis of multimodal single-cell data. "
        "Cell 184, 3573\u20133587 (2021)."
    ),
}


@pytest.mark.parametrize("style", sorted(STYLES))
def test_a_full_reference_gives_its_title_author_year_and_volume(style):
    parsed = parse(STYLES[style])
    assert parsed is not None
    assert parsed.title == HAO_TITLE
    assert parsed.first_author == "Hao"
    assert parsed.year == 2021
    assert parsed.volume == "184"


@pytest.mark.parametrize("style", sorted(STYLES))
def test_a_full_reference_is_searched_by_title_first_and_whole_last(style):
    text = STYLES[style]
    out = queries(text)
    assert out[0] == f"{HAO_PHRASE} AND PUB_YEAR:2021"
    assert out[1] == HAO_PHRASE
    assert out[2] == 'AUTH:"Hao" AND PUB_YEAR:2021 AND VOLUME:184'
    assert out[-1] == " ".join(text.split())


def test_a_long_author_list_is_not_taken_for_the_title():
    text = (
        "Chung GT, Lou WP, Chow C, To KF, Choy KW, Leung AW, Tong CY, Yuen JW, Ko CW, "
        "Yip TT, Busson P, Lo KW. Constitutive activation of distinct NF-κB signals in "
        "EBV-associated nasopharyngeal carcinoma. J Pathol. 2013;231(3):311-322."
    )
    parsed = parse(text)
    assert parsed.title == (
        "Constitutive activation of distinct NF-κB signals in EBV-associated "
        "nasopharyngeal carcinoma"
    )
    assert parsed.first_author == "Chung"


def test_a_four_word_journal_does_not_beat_the_title():
    text = (
        "Wu KE, Yost KE, Chang HY, Zou J. BABEL enables cross-modality translation "
        "between multiomic profiles at single-cell resolution. Proc Natl Acad Sci U S A. "
        "2021;118(15):e2023070118."
    )
    assert parse(text).title.startswith("BABEL enables cross-modality translation")


def test_a_title_with_a_full_stop_in_it_keeps_its_longest_part():
    text = (
        "Uhlén M, Fagerberg L, Hallström BM. Proteomics. Tissue-based map of the human "
        "proteome. Science. 2015;347(6220):1260419."
    )
    assert parse(text).title == "Tissue-based map of the human proteome"


def test_initials_first_and_a_question_mark():
    parsed = parse("J. Smith, A. Jones. Is the mouse brain a good model? Nature 2020;580:1-5.")
    assert parsed.first_author == "Smith"
    assert parsed.title == "Is the mouse brain a good model?"


def test_the_journal_locator_form_is_searched_by_author_year_volume_and_journal():
    text = "Collins et al., Cancer Res 2005;65:10946-10951"
    parsed = parse(text)
    assert (parsed.first_author, parsed.year, parsed.journal, parsed.volume, parsed.title) == (
        "Collins",
        2005,
        "Cancer Res",
        "65",
        None,
    )
    assert queries(text) == [
        'AUTH:"Collins" AND PUB_YEAR:2005 AND VOLUME:65 AND JOURNAL:"Cancer Res"',
        text,
    ]


@pytest.mark.parametrize(
    "text",
    [
        "Salay 2018 Nature midline thalamic circuit",
        "Yao 2023 whole mouse brain atlas",
        "the Seurat v4 paper",
        "R et al., Lancet 2016;388:1659-1724",  # a consortium mangled to one letter
    ],
)
def test_text_without_parts_to_find_is_searched_as_it_is(text):
    assert parse(text) is None
    assert queries(text) == [text]


def test_quotes_and_brackets_in_a_title_cannot_break_the_phrase():
    text = 'Doe J, Roe K. The "atlas" of [mouse] cells: a (re)view. Cell. 2020;1(1):1-2.'
    assert queries(text)[0] == 'TITLE:"The atlas of mouse cells a re view" AND PUB_YEAR:2020'
