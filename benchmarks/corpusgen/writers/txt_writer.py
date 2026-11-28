"""``.txt``: blocks of about 1,500 words cut on paragraph boundaries.

UTF-8 with a byte-order mark, as Windows editors write it, so that short accented texts are not
mistaken for a legacy code page by extractors.
"""

from __future__ import annotations

from benchmarks.corpusgen.model import DocSpec
from benchmarks.corpusgen.writers.common import WORDS_PER_BLOCK, text_lines


def locate(spec: DocSpec) -> list[str]:
    """A unit gets the block in which it starts."""
    locators: dict[int, str] = {}
    block, words = 1, 0
    for text, index in text_lines(spec, False):
        count = len(text.split())
        if words and words + count > WORDS_PER_BLOCK:
            block, words = block + 1, 0
        words += count
        locators.setdefault(index, f"block={block}")
    return [locators.get(index, f"block={block}") for index in range(len(spec.units))]


def write(spec: DocSpec) -> bytes:
    return ("\n\n".join(text for text, _ in text_lines(spec, False)) + "\n").encode("utf-8-sig")
