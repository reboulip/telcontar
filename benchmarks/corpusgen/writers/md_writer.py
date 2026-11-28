"""``.md``: one ``#``/``##`` section per unit.

UTF-8 with a byte-order mark: without it, markitdown's charset guess sometimes decodes accented
French as another code page.
"""

from __future__ import annotations

from benchmarks.corpusgen.model import DocSpec
from benchmarks.corpusgen.writers.common import section_locators, text_lines

locate = section_locators


def write(spec: DocSpec) -> bytes:
    return ("\n\n".join(text for text, _ in text_lines(spec, True)) + "\n").encode("utf-8-sig")
