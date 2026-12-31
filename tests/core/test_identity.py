"""Base identity sheet: block rendering, merge into a README, read-back of edits."""

from __future__ import annotations

from pathlib import Path

import pytest

from telcontar.core.identity import (
    BEGIN_MARKER,
    END_MARKER,
    SECTION_NAMES,
    IdentitySheet,
    SheetSection,
    merge_readme,
    read_back,
    read_readme,
    render_block,
    write_readme,
)
from telcontar.core.provenance import FieldSource

AT = "2026-12-05T09:00:00.000Z"


def section(name: str, text: str) -> SheetSection:
    return SheetSection(
        name=name, text=text, source=FieldSource.local_llm, producer="discovery", at=AT
    )


def make_sheet() -> IdentitySheet:
    return IdentitySheet(
        sections=[
            section("purpose", "Run the SIRH project.\n\nSecond paragraph."),
            section("audience", "The project team."),
            section("scope", "HR systems only."),
        ]
    )


def by_name(sheet: IdentitySheet) -> dict[str, SheetSection]:
    return {s.name: s for s in sheet.sections}


def test_the_sections_of_older_sheets_stay_known() -> None:
    assert len(set(SECTION_NAMES)) == len(SECTION_NAMES)
    old = "theme_domain purpose audience scope organisation naming profile key_concepts main_actors"
    assert {*old.split(), "reference_documents"} <= set(SECTION_NAMES)


def test_unknown_section_and_duplicate_section_are_rejected() -> None:
    with pytest.raises(ValueError):
        section("nope", "x")
    with pytest.raises(ValueError):
        IdentitySheet(sections=[section("scope", "a"), section("scope", "b")])


@pytest.mark.parametrize("marker", ["tct:begin", "tct:end", "tct:section", END_MARKER])
def test_text_with_a_marker_string_is_rejected(marker: str) -> None:
    with pytest.raises(ValueError):
        section("scope", f"before {marker} after")


def test_render_has_markers_and_anchors() -> None:
    block = render_block(make_sheet())
    lines = block.split("\n")
    assert lines[0] == BEGIN_MARKER
    assert lines[-1] == END_MARKER
    assert "<!-- tct:section purpose unconfirmed -->" in lines
    assert "Second paragraph." in lines


def test_new_file_is_just_the_block() -> None:
    sheet = make_sheet()
    assert merge_readme(None, sheet) == render_block(sheet) + "\n"


def test_render_then_read_back_changes_nothing() -> None:
    sheet = make_sheet()
    text = merge_readme("# Title\n\nHello\n", sheet)  # no markers yet
    assert text is None
    text = "# Title\n\nHello\n\n" + render_block(sheet) + "\n\nBye\n"
    back = read_back(text, sheet)
    assert back == sheet
    assert {s.status for s in back.sections} == {"hypothesis"}


def test_edited_section_becomes_confirmed_human() -> None:
    sheet = make_sheet()
    text = render_block(sheet).replace("The project team.", "The whole company.\n\nAdded.")
    back = read_back(text, sheet)
    assert back is not None
    edited = by_name(back)["audience"]
    assert edited.status == "confirmed"
    assert edited.source is FieldSource.human
    assert edited.producer == "human"
    assert edited.at == AT
    assert edited.text == "The whole company.\n\nAdded."
    assert by_name(back)["purpose"] == by_name(sheet)["purpose"]
    assert by_name(back)["scope"].status == "hypothesis"


def test_added_paragraph_without_anchor_belongs_to_the_section_above() -> None:
    sheet = make_sheet()
    text = render_block(sheet).replace("HR systems only.", "HR systems only.\n\nAnd payroll.")
    back = read_back(text, sheet)
    assert back is not None
    assert by_name(back)["scope"].text == "HR systems only.\n\nAnd payroll."
    assert by_name(back)["scope"].status == "confirmed"


def test_lines_before_the_first_anchor_are_ignored() -> None:
    sheet = make_sheet()
    text = render_block(sheet).replace(
        BEGIN_MARKER, BEGIN_MARKER + "\nA stray note before any section."
    )
    assert read_back(text, sheet) == sheet


def test_deleted_section_means_no_change() -> None:
    sheet = make_sheet()
    text = render_block(sheet).replace(
        "<!-- tct:section audience unconfirmed -->\nThe project team.\n", ""
    )
    assert "audience" not in text
    assert read_back(text, sheet) == sheet


def test_reworded_begin_marker_still_counts() -> None:
    sheet = make_sheet()
    text = render_block(sheet).replace(BEGIN_MARKER, "<!-- tct:begin mine -->")
    assert read_back(text, sheet) == sheet
    merged = merge_readme(text, sheet)
    assert merged is not None
    assert merged.startswith(BEGIN_MARKER)


@pytest.mark.parametrize(
    "text",
    [
        "no markers at all\n",
        "<!-- tct:begin x -->\nonly begin\n",
        "only end\n<!-- tct:end -->\n",
        "<!-- tct:end -->\n<!-- tct:begin x -->\n",
        "<!-- tct:begin a -->\n<!-- tct:end -->\n<!-- tct:begin b -->\n<!-- tct:end -->\n",
        "<!-- tct:begin a -->\n<!-- tct:end -->\n<!-- tct:end -->\n",
    ],
)
def test_broken_markers_give_none(text: str, tmp_path: Path) -> None:
    sheet = make_sheet()
    path = tmp_path / "README.md"
    write_readme(path, text, tmp_path / "tmp")
    assert merge_readme(read_readme(path) or "", sheet) is None
    assert read_back(text, sheet) is None
    assert path.read_bytes() == text.encode()  # the caller got None and wrote nothing


def test_duplicate_and_unknown_anchor_give_none() -> None:
    sheet = make_sheet()
    block = render_block(sheet)
    duplicate = block.replace(END_MARKER, "<!-- tct:section scope -->\nagain\n" + END_MARKER)
    assert read_back(duplicate, sheet) is None
    unknown = block.replace(END_MARKER, "<!-- tct:section naming -->\nx\n" + END_MARKER)
    assert read_back(unknown, sheet) is None
    mangled = block.replace(END_MARKER, "<!-- tct:section  scope -->\n" + END_MARKER)
    assert read_back(mangled, sheet) is None


def test_edit_holding_a_marker_string_gives_none() -> None:
    sheet = make_sheet()
    text = render_block(sheet).replace("The project team.", "see x <!-- tct:end --> y")
    assert read_back(text, sheet) is None


def test_merge_keeps_text_outside_the_markers_byte_identical() -> None:
    old = IdentitySheet(sections=[section("purpose", "Old.")])
    new = make_sheet()
    before = "# Mine  \n\n\tindented\n"
    after = "\n\nFooter without final newline"
    existing = before + render_block(old) + after
    merged = merge_readme(existing, new)
    assert merged == before + render_block(new) + after
    assert merge_readme(merged, new) == merged  # idempotent


def test_end_line_ending_is_kept() -> None:
    sheet = make_sheet()
    merged = merge_readme("x\n" + render_block(sheet), sheet)
    assert merged is not None
    assert merged.endswith(END_MARKER)  # no newline was invented


def test_crlf_and_bom_survive_write_and_read(tmp_path: Path) -> None:
    sheet = make_sheet()
    old = IdentitySheet(sections=[section("purpose", "Old.")])
    existing = "﻿# Title\r\n\r\n" + render_block(old, "\r\n") + "\r\n\r\nTail\r\n"
    path = tmp_path / "README.md"
    path.write_bytes(existing.encode("utf-8"))
    text = read_readme(path)
    assert text == existing
    merged = merge_readme(text, sheet)
    assert merged is not None
    assert "\n" not in merged.replace("\r\n", "")  # every line end is still CRLF
    assert merged == "﻿# Title\r\n\r\n" + render_block(sheet, "\r\n") + "\r\n\r\nTail\r\n"
    write_readme(path, merged, path.parent / "tmp")
    raw = path.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf# Title\r\n")
    assert raw.endswith(b"\r\n\r\nTail\r\n")
    assert read_back(read_readme(path) or "", sheet) == sheet


def test_read_back_on_a_crlf_block() -> None:
    sheet = make_sheet()
    text = render_block(sheet, "\r\n").replace("The project team.", "Everyone.")
    back = read_back(text, sheet)
    assert back is not None
    assert by_name(back)["audience"].text == "Everyone."
    assert by_name(back)["purpose"].status == "hypothesis"


def test_missing_and_non_utf8_readme_give_none(tmp_path: Path) -> None:
    assert read_readme(tmp_path / "README.md") is None
    path = tmp_path / "README.md"
    path.write_bytes(b"caf\xe9 \xff\n")
    assert read_readme(path) is None


def test_an_unconfirmed_section_says_so_in_its_anchor_only() -> None:
    sheet = make_sheet()
    block = render_block(sheet)
    assert "<!-- tct:section audience unconfirmed -->\nThe project team." in block
    assert read_back(block, sheet) == sheet
    before = block.replace(" unconfirmed -->", " -->\n_(hypothesis)_")  # written before 2.4
    assert before != block and read_back(before, sheet) == sheet
    confirmed = IdentitySheet(
        sections=[
            s.model_copy(update={"status": "confirmed"}) if s.name == "audience" else s
            for s in sheet.sections
        ]
    )
    assert "audience -->\nThe project team." in render_block(confirmed)


def test_a_section_with_no_text_is_left_out_and_comes_back() -> None:
    sheet = IdentitySheet(sections=[section("purpose", "Run it."), section("careful", " ")])
    assert "careful" not in render_block(sheet)
    assert read_back(render_block(sheet), sheet) == sheet


def test_the_same_words_elsewhere_in_a_section_are_a_real_edit() -> None:
    sheet = make_sheet()
    text = render_block(sheet).replace("The project team.", "The project team.\n_(hypothesis)_")
    back = read_back(text, sheet)
    assert back is not None
    audience = {s.name: s for s in back.sections}["audience"]
    assert audience.status == "confirmed" and "_(hypothesis)_" in audience.text


def test_a_readme_that_is_a_folder_reads_as_nothing(tmp_path: Path) -> None:
    (tmp_path / "README.md").mkdir()
    assert read_readme(tmp_path / "README.md") is None
