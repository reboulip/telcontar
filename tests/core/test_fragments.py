"""The fragmenter: cut rules per format, poor-fragment merge, hashes, and the synthetic corpora."""

from __future__ import annotations

import pytest

from benchmarks.corpusgen.cache import ensure_corpus, load_ground_truth
from telcontar.core.extraction.fragments import (
    BLOCK_WORDS,
    FRAGMENTER,
    Unit,
    body_words,
    fragment_text,
    merge_poor,
    split_units,
    text_hash,
)
from telcontar.core.extraction.text import extract

RICH = " ".join(f"w{i}" for i in range(40))  # 40 words: not poor


def locators(text: str, suffix: str) -> list[str]:
    return [f.locator for f in fragment_text(text, suffix)]


# -- per format -----------------------------------------------------------------------------------


def test_a_deck_is_cut_by_slide_and_the_marker_line_is_not_in_the_text() -> None:
    text = (
        "<!-- Slide number: 1 -->\n# Title\nsub title\n\n"
        f"<!-- Slide number: 2 -->\n# Plan\n{RICH}\n\n"
        f"<!-- Slide number: 3 -->\n# Risks\n{RICH}\n\n### Notes:\nspeaker words\n"
    )
    fragments = fragment_text(text, ".pptx")
    # Slide 1 has 2 words of body (the heading does not count): it merges into slide 2.
    assert [f.locator for f in fragments] == ["slide=2", "slide=3"]
    assert fragments[0].units == ("slide=1", "slide=2")
    assert text[fragments[1].start : fragments[1].end].startswith("# Risks")


def test_a_pdf_is_cut_by_page_and_an_empty_page_keeps_the_numbers() -> None:
    text = f"{RICH}\f\f{RICH}\f"
    units = split_units(text, ".pdf")
    assert [(u.locator, u.words) for u in units] == [("page=1", 40), ("page=2", 0), ("page=3", 40)]
    assert locators(text, ".pdf") == ["page=1", "page=3"]  # the empty page 2 merges forward


def test_sections_use_dotted_ordinals_and_text_before_the_first_heading_is_section_zero() -> None:
    text = f"{RICH}\n\n# A\n\n{RICH}\n\n## A1\n\n{RICH}\n\n## A2\n\n{RICH}\n\n# B\n\n{RICH}\n"
    assert [u.locator for u in split_units(text, ".docx")] == [
        "section=0",
        "section=1",
        "section=1.1",
        "section=1.2",
        "section=2",
    ]


def test_headings_in_a_code_fence_and_below_level_two_do_not_open_a_section() -> None:
    text = f"# A\n\n{RICH}\n\n```\n# not a heading\n```\n\n### small\n\n{RICH}\n"
    assert [u.locator for u in split_units(text, ".md")] == ["section=1"]


def test_a_section_format_with_no_heading_falls_back_to_blocks() -> None:
    assert locators(f"{RICH}\n\n{RICH}", ".docx") == ["block=1"]


def test_a_sheet_is_a_fragment_and_a_long_one_is_cut_in_blocks_of_200_rows() -> None:
    row = "| " + " | ".join(f"c{i}" for i in range(6)) + " |"
    short = (
        f"## Jalons\n| a | b |\n| --- | --- |\n{row}\n\n## Notes\n| x | y |\n| --- | --- |\n{row}\n"
    )
    assert [u.locator for u in split_units(short, ".xlsx")] == ["sheet=Jalons", "sheet=Notes"]
    rows = "\n".join(row for _ in range(449))  # header + 449 rows = 450 spreadsheet rows
    long = f"## Big\n| a | b |\n| --- | --- |\n{rows}\n"
    assert [u.locator for u in split_units(long, ".xlsx")] == [
        "sheet=Big,rows=1-200",
        "sheet=Big,rows=201-400",
        "sheet=Big,rows=401-450",
    ]


def test_spreadsheet_conversion_noise_is_not_counted_as_words() -> None:
    table = "| Unnamed: 1 | b |\n| --- | --- |\n| NaN | two words |\n"
    assert body_words(table, noise=True) == 3
    assert body_words(table, noise=False) == 6


def test_a_csv_is_one_sheet_named_csv_and_long_ones_are_cut_in_row_blocks() -> None:
    lines = [f"AN-{i};paie;Faible;Ouvert" for i in range(450)]
    assert locators("\n".join(lines[:3]), ".csv") == ["sheet=csv"]
    assert [u.locator for u in split_units("\n".join(lines), ".csv")] == [
        "sheet=csv,rows=1-200",
        "sheet=csv,rows=201-400",
        "sheet=csv,rows=401-450",
    ]


def test_a_mail_is_one_message_and_a_text_is_cut_in_blocks_between_paragraphs() -> None:
    assert locators("From: a\n\nbody", ".eml") == ["msg=1"]
    paragraph = " ".join("w" for _ in range(400))
    text = "\n\n".join([paragraph] * 8)  # 3,200 words
    units = split_units(text, ".txt")
    assert [u.locator for u in units] == ["block=1", "block=2", "block=3"]
    assert [u.words for u in units] == [1200, 1200, 800]  # 3 + 3 + 2 paragraphs, never cut inside
    assert all(u.words <= BLOCK_WORDS for u in units)


def test_a_unit_over_3000_words_is_cut_into_parts_on_paragraph_boundaries() -> None:
    paragraph = " ".join("w" for _ in range(500))
    text = "# Big\n\n" + "\n\n".join([paragraph] * 8)  # 4,000 words under one heading
    parts = [u.locator for u in split_units(text, ".md")]
    assert parts == ["section=1,part=1", "section=1,part=2", "section=1,part=3"]


def test_a_blank_text_has_no_fragment() -> None:
    assert fragment_text("", ".pdf") == [] and fragment_text("\n \f \n", ".pdf") == []


# -- merge ----------------------------------------------------------------------------------------


def unit(locator: str, words: int, start: int) -> Unit:
    return Unit(locator, start, start + 10, words)


def test_a_poor_unit_merges_into_the_next_rich_one_and_a_trailing_one_into_the_previous() -> None:
    units = [unit("a", 5, 0), unit("b", 50, 20), unit("c", 40, 40), unit("d", 3, 60)]
    merged = merge_poor(units)
    assert [(m.locator, m.units, m.start, m.end) for m in merged] == [
        ("b", ("a", "b"), 0, 30),
        ("c", ("c", "d"), 40, 70),
    ]


def test_with_no_rich_unit_the_whole_text_is_one_fragment_with_the_last_locator() -> None:
    merged = merge_poor([unit("a", 5, 0), unit("b", 6, 20)])
    assert [(m.locator, m.units, m.start, m.end) for m in merged] == [("b", ("a", "b"), 0, 30)]


# -- hash, ids and sizes --------------------------------------------------------------------------


def test_the_hash_ignores_marker_lines_and_whitespace_but_not_words() -> None:
    assert text_hash("<!-- Slide number: 4 -->\n# T\n a  b ") == text_hash("# T a b")
    assert text_hash("a b") != text_hash("a c")
    assert text_hash("a").startswith("sha256:") and len(text_hash("a")) == len("sha256:") + 64


def test_a_fragment_has_an_id_a_hash_and_a_size() -> None:
    (fragment,) = fragment_text(RICH, ".txt", "sha256:abc")
    assert fragment.fragment_id == "sha256:abc#block=1"
    assert fragment.chars == len(RICH) and fragment.tokens == -(-len(RICH) // 4)
    assert fragment.text_hash == text_hash(RICH)
    assert FRAGMENTER == "tct-fragment@1"


# -- the synthetic corpora ------------------------------------------------------------------------


@pytest.mark.parametrize("corpus", ["household", "sirh", "labo"])
def test_the_fragments_match_the_ground_truth_of_the_synthetic_corpora(corpus: str) -> None:
    """For every document with text, the rich fragments of the generator are ours, in order, and
    their count is the count the manifest records."""
    root = ensure_corpus(corpus, "S")
    truth = load_ground_truth(root)
    checked = 0
    for entry in truth["documents"]:
        if entry.get("expected_failure") or entry["format"] == "png" or not entry.get("fragments"):
            continue
        path = root / "tree" / entry["path"]
        with path.open("rb") as stream:
            text = extract(stream, path.name).replace("\r\n", "\n")
        found = fragment_text(text, "." + entry["format"])
        listed = entry["fragment_list"]
        rich = [item["locator"] for item in listed if not item["poor"]]
        expected = rich or [listed[-1]["locator"]]
        assert [f.locator for f in found] == expected, entry["path"]
        assert len(found) == entry["fragments"], entry["path"]
        checked += 1
    assert checked > 20
