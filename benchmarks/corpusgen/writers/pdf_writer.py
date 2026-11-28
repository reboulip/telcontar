"""``.pdf`` with a real text layer: one page per unit.

The standard fonts only cover cp1252, which is enough for French, German and English.
"""

from __future__ import annotations

import io

from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import simpleSplit
from reportlab.pdfgen.canvas import Canvas

from benchmarks.corpusgen.model import DocSpec

_MARGIN = 56
_FONT, _BOLD, _SIZE, _LEADING = "Helvetica", "Helvetica-Bold", 10, 15


def locate(spec: DocSpec) -> list[str]:
    return [f"page={number}" for number in range(1, len(spec.units) + 1)]


def write(spec: DocSpec) -> bytes:
    buffer = io.BytesIO()
    width, height = A4
    canvas = Canvas(buffer, pagesize=A4, invariant=1, pageCompression=1)
    meta = spec.metadata
    canvas.setTitle(meta.title or "")
    canvas.setAuthor(meta.author or "")
    canvas.setSubject("")
    canvas.setCreator(meta.application or "")
    if meta.created:
        stamp = canvas._doc._timeStamp  # invariant mode pins 2000-01-01; use the spec's date
        parts = meta.created.rstrip("Z").replace("T", "-").replace(":", "-").split("-")
        year, month, day, hour, minute, second = (int(part) for part in parts)
        stamp.YMDhms = (year, month, day, hour, minute, second)

    for unit in spec.units:
        y = height - _MARGIN
        blocks = [(_BOLD, unit.heading)] + [(_FONT, text) for text in unit.paragraphs]
        blocks += [(_FONT, "   ".join(row)) for row in unit.table]
        for font, text in blocks:
            text.encode("cp1252")  # fail loudly instead of drawing black boxes
            canvas.setFont(font, _SIZE)
            for line in simpleSplit(text, font, _SIZE, width - 2 * _MARGIN):
                if y < _MARGIN:
                    raise ValueError(f"unit {unit.heading!r} does not fit on one page")
                canvas.drawString(_MARGIN, y, line)
                y -= _LEADING
            y -= _LEADING / 2
        canvas.showPage()
    canvas.save()
    return buffer.getvalue()
