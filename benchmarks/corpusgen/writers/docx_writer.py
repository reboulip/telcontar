"""``.docx``: one heading (level 1 or 2) per unit."""

from __future__ import annotations

import io

import docx

from benchmarks.corpusgen.model import DocSpec
from benchmarks.corpusgen.writers import ooxml
from benchmarks.corpusgen.writers.common import section_locators

locate = section_locators


def write(spec: DocSpec) -> bytes:
    document = docx.Document()
    for unit in spec.units:
        document.add_heading(unit.heading, level=unit.level)
        for text in unit.paragraphs:
            document.add_paragraph(text)
        if unit.table:
            table = document.add_table(rows=len(unit.table), cols=len(unit.table[0]))
            table.style = "Table Grid"
            for row, values in zip(table.rows, unit.table, strict=True):
                for cell, value in zip(row.cells, values, strict=True):
                    cell.text = value
    buffer = io.BytesIO()
    document.save(buffer)
    return ooxml.finalize(buffer.getvalue(), spec.metadata)
