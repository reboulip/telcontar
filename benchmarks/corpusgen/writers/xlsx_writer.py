"""``.xlsx``: paragraphs then table rows, in the unit's sheet."""

from __future__ import annotations

import io

from openpyxl import Workbook

from benchmarks.corpusgen.model import DocSpec
from benchmarks.corpusgen.writers import ooxml
from benchmarks.corpusgen.writers.common import table_locators


def _sheets(spec: DocSpec) -> list[str]:
    return [unit.sheet or f"Feuil{n}" for n, unit in enumerate(spec.units, start=1)]


def locate(spec: DocSpec) -> list[str]:
    return table_locators(_sheets(spec), spec.units)


def write(spec: DocSpec) -> bytes:
    workbook = Workbook()
    workbook.remove(workbook.active)
    for name, unit in zip(_sheets(spec), spec.units, strict=True):
        sheet = workbook[name] if name in workbook.sheetnames else workbook.create_sheet(name)
        for row in unit.table:
            sheet.append(row)
        for text in unit.paragraphs:
            sheet.append([text])
    buffer = io.BytesIO()
    workbook.save(buffer)
    return ooxml.finalize(buffer.getvalue(), spec.metadata)
