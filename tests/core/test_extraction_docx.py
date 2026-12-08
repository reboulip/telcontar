"""A real ``.docx`` goes through markitdown and keeps its headings, so the fragmenter finds sections.

This is the one test that must see the newest markitdown and mammoth (``fresh-deps.yml`` runs it
weekly): a release that stops producing ``#`` headings would silently turn every Word document
into one ``block=N`` fragment.
"""

from __future__ import annotations

import io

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
