"""Locator rules shared by several formats (specs/knowledge-model.md, "Fragments")."""

from __future__ import annotations

from benchmarks.corpusgen.model import DocSpec, Unit

ROWS_PER_BLOCK = 200
WORDS_PER_BLOCK = 1500  # the generator's stand-in for "~1,500 tokens"


def section_locators(spec: DocSpec) -> list[str]:
    """``section=<dotted ordinal>`` for titled sections of heading level 1 and 2."""
    chapter = sub = 0
    locators = []
    for unit in spec.units:
        if unit.level == 1:
            chapter, sub = chapter + 1, 0
            locators.append(f"section={chapter}")
        elif unit.level == 2 and chapter:
            sub += 1
            locators.append(f"section={chapter}.{sub}")
        else:
            raise ValueError(f"heading level {unit.level} cannot open a section here")
    return locators


def table_locators(sheets: list[str], units: list[Unit]) -> list[str]:
    """``sheet=<name>``, or ``sheet=<name>,rows=a-b`` for sheets longer than 200 rows.

    Consecutive units of one sheet are appended to it; a long sheet takes one unit per block of
    200 rows. Rows are spreadsheet row numbers, header included.
    """
    totals: dict[str, int] = {}
    for sheet, unit in zip(sheets, units, strict=True):
        totals[sheet] = totals.get(sheet, 0) + len(unit.table)
    done: dict[str, int] = {}
    locators = []
    for sheet, unit in zip(sheets, units, strict=True):
        start = done.get(sheet, 0)
        done[sheet] = start + len(unit.table)
        if totals[sheet] <= ROWS_PER_BLOCK:
            locators.append(f"sheet={sheet}")
            continue
        if start % ROWS_PER_BLOCK or len(unit.table) > ROWS_PER_BLOCK:
            raise ValueError(f"sheet {sheet!r}: give one unit per block of {ROWS_PER_BLOCK} rows")
        locators.append(f"sheet={sheet},rows={start + 1}-{done[sheet]}")
    return locators


def text_lines(spec: DocSpec, heading_mark: bool) -> list[tuple[str, int]]:
    """The plain-text rendering as (paragraph, unit index) pairs."""
    paragraphs: list[tuple[str, int]] = []
    for index, unit in enumerate(spec.units):
        if unit.heading:
            mark = "#" * unit.level + " " if heading_mark else ""
            paragraphs.append((mark + unit.heading, index))
        paragraphs.extend((text, index) for text in unit.paragraphs)
        if unit.table:
            rows = ["| " + " | ".join(row) + " |" for row in unit.table]
            if heading_mark:
                rows.insert(1, "|" + " --- |" * len(unit.table[0]))
            paragraphs.append(("\n".join(rows), index))
    return paragraphs
