"""One writer per format.

A writer is a module with two pure functions of a :class:`~benchmarks.corpusgen.model.DocSpec`:

- ``locate(spec) -> list[str]``: the fragment locator of each unit, in order (several units may
  share one locator);
- ``write(spec) -> bytes``: the file, byte-identical for equal content.

Neither may read ``spec.key`` or ``spec.path``.
"""

from __future__ import annotations

from types import ModuleType

from benchmarks.corpusgen.writers import (
    csv_writer,
    docx_writer,
    eml,
    md_writer,
    pdf_writer,
    png_writer,
    pptx_writer,
    txt_writer,
    xlsx_writer,
)

WRITERS: dict[str, ModuleType] = {
    "csv": csv_writer,
    "docx": docx_writer,
    "eml": eml,
    "md": md_writer,
    "pdf": pdf_writer,
    "png": png_writer,
    "pptx": pptx_writer,
    "txt": txt_writer,
    "xlsx": xlsx_writer,
}
