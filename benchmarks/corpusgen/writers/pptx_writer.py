"""``.pptx``: one slide per unit, speaker notes included."""

from __future__ import annotations

import io

from pptx import Presentation
from pptx.util import Inches

from benchmarks.corpusgen.model import DocSpec
from benchmarks.corpusgen.writers import ooxml

_TITLE_SLIDE, _TITLE_AND_CONTENT, _TITLE_ONLY = 0, 1, 5


def locate(spec: DocSpec) -> list[str]:
    return [f"slide={number}" for number in range(1, len(spec.units) + 1)]


def write(spec: DocSpec) -> bytes:
    deck = Presentation()
    for index, unit in enumerate(spec.units):
        if index == 0:
            layout = _TITLE_SLIDE
        elif unit.paragraphs:
            layout = _TITLE_AND_CONTENT
        else:
            layout = _TITLE_ONLY
        slide = deck.slides.add_slide(deck.slide_layouts[layout])
        slide.shapes.title.text = unit.heading
        if unit.paragraphs:
            slide.placeholders[1].text = "\n".join(unit.paragraphs)
        if unit.table:
            frame = slide.shapes.add_table(
                len(unit.table),
                len(unit.table[0]),
                Inches(0.5),
                Inches(4.5),
                Inches(9),
                Inches(0.3 * len(unit.table)),
            )
            for r, values in enumerate(unit.table):
                for c, value in enumerate(values):
                    frame.table.cell(r, c).text = value
        if unit.notes:
            slide.notes_slide.notes_text_frame.text = "\n".join(unit.notes)
    buffer = io.BytesIO()
    deck.save(buffer)
    return ooxml.finalize(buffer.getvalue(), spec.metadata)
