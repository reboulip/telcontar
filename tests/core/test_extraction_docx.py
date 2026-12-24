"""What the readers take from Office files: headings, tables, and the parts people forget."""

from __future__ import annotations

import io

import openpyxl
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE

from telcontar.core.extraction.fragments import fragment_text
from telcontar.core.extraction.text import extract
from tests.support.prequal import ooxml_bytes

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
STYLES = (
    f'<?xml version="1.0"?><w:styles {W}>'
    '<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/></w:style>'
    '<w:style w:type="paragraph" w:styleId="Heading2"><w:name w:val="heading 2"/></w:style>'
    "</w:styles>"
).encode()
RICH = " ".join(f"word{i}" for i in range(40))


def paragraph(text: str, style: str | None = None) -> str:
    props = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else ""
    return f"<w:p>{props}<w:r><w:t>{text}</w:t></w:r></w:p>"


def test_word_headings_become_sections() -> None:
    body = "".join(
        [
            paragraph("Scope", "Heading1"),
            paragraph(RICH),
            paragraph("Detail", "Heading2"),
            paragraph(RICH),
            paragraph("Risks", "Heading1"),
            paragraph(RICH),
        ]
    )
    document = f'<?xml version="1.0"?><w:document {W}><w:body>{body}</w:body></w:document>'.encode()
    data = ooxml_bytes("docx", members={"word/document.xml": document, "word/styles.xml": STYLES})
    text = extract(io.BytesIO(data), "plan.docx")
    assert [f.locator for f in fragment_text(text, ".docx")] == [
        "section=1",
        "section=1.1",
        "section=2",
    ]


def word(body: str) -> str:
    document = f'<?xml version="1.0"?><w:document {W}><w:body>{body}</w:body></w:document>'.encode()
    data = ooxml_bytes("docx", members={"word/document.xml": document, "word/styles.xml": STYLES})
    return extract(io.BytesIO(data), "plan.docx")


def test_word_controls_changes_boxes_and_tables_are_read_once() -> None:
    mc = 'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"'
    box = f"<w:txbxContent>{paragraph('boxed')}</w:txbxContent>"
    text = word(
        f"<w:sdt><w:sdtContent>{paragraph('controlled')}</w:sdtContent></w:sdt>"
        "<w:p><w:ins><w:r><w:t>added</w:t></w:r></w:ins>"
        "<w:del><w:r><w:delText>deleted</w:delText></w:r></w:del>"
        "<w:moveFrom><w:r><w:t>moved away</w:t></w:r></w:moveFrom>"
        f"<w:r><mc:AlternateContent {mc}><mc:Choice>{box}</mc:Choice>"
        f"<mc:Fallback>{box}</mc:Fallback></mc:AlternateContent></w:r></w:p>"
        f"<w:tbl><w:tr><w:tc>{paragraph('a')}</w:tc><w:tc>{paragraph('b')}</w:tc></w:tr>"
        f"<w:tr><w:tc>{paragraph('c')}{paragraph('d')}</w:tc></w:tr></w:tbl>"
    )
    assert text == "controlled\n\nadded\nboxed\n\n| a | b |\n| --- | --- |\n| c d |"


def test_a_deck_gives_its_titles_groups_charts_and_notes() -> None:
    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[5])
    slide.shapes.add_group_shape().shapes.add_textbox(0, 0, 9, 9).text_frame.text = "grouped"
    figures = CategoryChartData()
    figures.categories = ["Q1", "Q2"]
    figures.add_series("Sales", (1.5, 2))
    slide.shapes.add_chart(XL_CHART_TYPE.PIE, 0, 0, 99, 99, figures)
    slide.shapes.title.text = "Results"
    slide.notes_slide.notes_text_frame.text = "say this"
    data = io.BytesIO()
    deck.save(data)
    assert extract(data, "a.pptx") == (
        "<!-- Slide number: 1 -->\n\n# Results\n\ngrouped\n\n"
        "|  | Q1 | Q2 |\n| --- | --- | --- |\n| Sales | 1.5 | 2 |\n\n### Notes:\nsay this"
    )


def test_a_sheet_keeps_its_empty_rows_inside_and_drops_those_at_the_end() -> None:
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = "S"
    sheet.append(["day", "n"])
    sheet["A4"] = "last"
    sheet["J90"].font = openpyxl.styles.Font(bold=True)  # a format, not a value
    data = io.BytesIO()
    book.save(data)
    assert extract(data, "a.xlsx") == "## S\n| day | n |\n| --- | --- |\n|  |\n|  |\n| last |"
