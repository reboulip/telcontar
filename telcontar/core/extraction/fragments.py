"""Fragments (AH1): a document's text cut into the pieces a model reads, with ids, hashes, sizes.

``fragment_text(text, suffix)`` is the pure part: the whole text of one file in, the fragments out
(offsets into that text). ``content_fragments(kb, content_id, lock)`` is the cached entry point: it
gives the whole text and its fragments, writes the ``fragment`` records (one per fragment, sharded
with their content) and a sidecar ``<hex>.fragments.json`` next to the cached text.

A fragment is a contiguous slice ``text[start:end]`` of the whole text. The cut rules follow the
generator of the synthetic corpora (``benchmarks/corpusgen``, ``specs/testing-validation.md``) so
the acceptance test can compare the counts: the unit of a format is a slide (``slide=N``), a page
(``page=N``), a section of heading level 1 or 2 (``section=N[.M]``, ``section=0`` before the first
heading), a sheet (``sheet=<name>``, in blocks of 200 rows ``sheet=<name>,rows=a-b``), a message
(``msg=1``) or a block of about 1,500 words (``block=N``). A unit under 30 words of body text
(heading excluded) is *poor*: it merges into the next unit, and a trailing poor unit into the
previous one. The merged fragment keeps the locator of the unit that absorbs the others and lists
every native locator it covers in ``units``. A unit over 3,000 words is cut on paragraph
boundaries (``<locator>,part=N``). Words are counted, not tokens: the stored ``tokens`` is
``ceil(chars / 4)``, the specification's fallback, so no tokenizer is needed.

``text_hash`` is the SHA-256 of the fragment text with its marker lines removed and its whitespace
collapsed, so a slide reused in another deck hashes the same.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Iterator
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import Any

from telcontar.core.extraction.formats import IMAGE_SUFFIXES
from telcontar.core.extraction.text import (
    _cache_path,  # pyright: ignore[reportPrivateUsage]
    extract_live,
)
from telcontar.core.repository.jsonl import write_atomic
from telcontar.core.state import search

FRAGMENTER = "tct-fragment@1"
"""Bump when the cut rules change: every sidecar and record written by an older one is redone."""

POOR_WORDS = 30
BLOCK_WORDS = 1500
PART_WORDS = 3000
ROWS_PER_BLOCK = 200
FRAGMENT_KIND = "fragment"

_SLIDE = re.compile(r"^<!-- Slide number: (\d+) -->$", re.M)
_HEADING = re.compile(r"^(#{1,2})[ \t]+\S")
_ANY_HEADING = re.compile(r"^#{1,6}[ \t]+\S")
_NOISE_CELL = re.compile(r"^(nan|unnamed: \d+)$", re.I)


@dataclass(frozen=True)
class Unit:
    """A native unit of a format: its locator, its span in the whole text, its body words."""

    locator: str
    start: int
    end: int
    words: int


@dataclass(frozen=True)
class Fragment:
    """A fragment: ``text[start:end]`` of the whole text, after the poor units were merged."""

    fragment_id: str
    seq: int
    locator: str
    units: tuple[str, ...]
    start: int
    end: int
    text_hash: str
    chars: int
    tokens: int


@dataclass(frozen=True)
class Fragmented:
    """The whole text of a content and its fragments (``fragments`` is empty for a blank text)."""

    text: str
    fragments: list[Fragment]

    def text_of(self, fragment: Fragment) -> str:
        return self.text[fragment.start : fragment.end]


# -- words ----------------------------------------------------------------------------------------


def _is_rule(cells: list[str]) -> bool:
    """A markdown table separator row (``| --- | :-: |``)."""
    return bool(cells) and all(cell and set(cell) <= set("-: ") for cell in cells)


def body_words(block: str, *, heading: bool = False, noise: bool = False) -> int:
    """Words of body text in ``block``: table syntax, marker lines and (with ``heading``) the first
    heading line do not count; the cells of a table do. ``noise`` also drops the ``NaN`` and
    ``Unnamed: N`` cells a spreadsheet conversion invents for empty cells."""
    count = 0
    pending_heading = heading
    for line in block.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("<!--") or stripped.startswith("### Notes:"):
            continue
        if pending_heading and _ANY_HEADING.match(stripped):
            pending_heading = False
            continue
        pending_heading = False
        if stripped.startswith("|"):
            cells = [cell.strip() for cell in stripped.strip("|").split("|")]
            if _is_rule(cells):
                continue
            count += sum(
                len(cell.split()) for cell in cells if not (noise and _NOISE_CELL.match(cell))
            )
        else:
            count += len(stripped.split())
    return count


def _csv_words(block: str) -> int:
    return sum(len(re.sub(r"[;,\t]", " ", line).split()) for line in block.splitlines())


def _trim(text: str, start: int, end: int) -> tuple[int, int]:
    while start < end and text[start].isspace():
        start += 1
    while end > start and text[end - 1].isspace():
        end -= 1
    return start, end


def _unit(
    text: str, locator: str, start: int, end: int, *, heading: bool = False, noise: bool = False
) -> Unit:
    start, end = _trim(text, start, end)
    return Unit(locator, start, end, body_words(text[start:end], heading=heading, noise=noise))


def _lines(text: str) -> Iterator[tuple[int, str]]:
    """Each line with its offset (the text only has ``\\n`` line ends)."""
    position = 0
    for line in text.split("\n"):
        yield position, line
        position += len(line) + 1


def _paragraphs(text: str, start: int, end: int) -> list[tuple[int, int]]:
    """The runs of non-blank lines inside ``text[start:end]`` as ``(start, end)`` spans."""
    spans: list[tuple[int, int]] = []
    run_start: int | None = None
    run_end = start
    for position, line in _lines(text[start:end]):
        if line.strip():
            if run_start is None:
                run_start = start + position
            run_end = start + position + len(line)
        elif run_start is not None:
            spans.append((run_start, run_end))
            run_start = None
    if run_start is not None:
        spans.append((run_start, run_end))
    return spans


# -- splitters ------------------------------------------------------------------------------------


def _slides(text: str) -> list[Unit] | None:
    marks = list(_SLIDE.finditer(text))
    if not marks:
        return None
    return [
        _unit(
            text,
            f"slide={mark.group(1)}",
            mark.end(),
            marks[i + 1].start() if i + 1 < len(marks) else len(text),
            heading=True,
        )
        for i, mark in enumerate(marks)
    ]


def _pages(text: str) -> list[Unit]:
    # A PDF text carries one form feed per page, empty pages included, so numbers stay absolute.
    parts = text.split("\f")
    if len(parts) > 1 and parts[-1] == "":
        parts.pop()
    units = []
    position = 0
    for number, part in enumerate(parts, start=1):
        units.append(_unit(text, f"page={number}", position, position + len(part)))
        position += len(part) + 1
    return units


def _sections(text: str) -> list[Unit] | None:
    heads: list[tuple[int, int]] = []
    fenced = False
    for position, line in _lines(text):
        if line.startswith(("```", "~~~")):
            fenced = not fenced
        elif not fenced and (match := _HEADING.match(line)):
            heads.append((position, len(match.group(1))))
    if not heads:
        return None
    units: list[Unit] = []
    if text[: heads[0][0]].strip():
        units.append(_unit(text, "section=0", 0, heads[0][0]))
    chapter = sub = 0
    for index, (position, level) in enumerate(heads):
        end = heads[index + 1][0] if index + 1 < len(heads) else len(text)
        if level == 1 or chapter == 0:
            chapter, sub = chapter + 1, 0
            locator = f"section={chapter}"
        else:
            sub += 1
            locator = f"section={chapter}.{sub}"
        units.append(_unit(text, locator, position, end, heading=True))
    return units


def _row_blocks(
    text: str, name: str, start: int, end: int, rows: list[tuple[int, int]], words: Any
) -> list[Unit]:
    """One unit per sheet, or one per block of 200 rows (header included, numbers as in a sheet)."""
    if len(rows) <= ROWS_PER_BLOCK:
        locator = f"sheet={name}"
        first, last = _trim(text, start, end)
        return [Unit(locator, first, last, words(text[first:last], True))]
    units = []
    for block in range(0, len(rows), ROWS_PER_BLOCK):
        chunk = rows[block : block + ROWS_PER_BLOCK]
        first = start if block == 0 else chunk[0][0]
        last = end if block + ROWS_PER_BLOCK >= len(rows) else chunk[-1][1]
        first, last = _trim(text, first, last)
        locator = f"sheet={name},rows={block + 1}-{block + len(chunk)}"
        units.append(Unit(locator, first, last, words(text[first:last], block == 0)))
    return units


def _sheets(text: str) -> list[Unit] | None:
    heads = [(pos, line[3:].strip()) for pos, line in _lines(text) if line.startswith("## ")]
    if not heads:
        return None
    units: list[Unit] = []
    for index, (position, name) in enumerate(heads):
        end = heads[index + 1][0] if index + 1 < len(heads) else len(text)
        rows: list[tuple[int, int]] = []
        for offset, line in _lines(text[position:end]):
            if line.startswith("|") and not _is_rule(
                [c.strip() for c in line.strip("|").split("|")]
            ):
                rows.append((position + offset, position + offset + len(line)))
        units += _row_blocks(
            text,
            name,
            position,
            end,
            rows,
            lambda block, first: body_words(block, heading=first, noise=True),
        )
    return units


def _csv(text: str) -> list[Unit]:
    # shortcut: one line is one row, so a quoted field that holds a line break counts as two rows;
    # upgrade to the csv module's row reader when such files matter.
    rows = [(pos, pos + len(line)) for pos, line in _lines(text) if line.strip()]
    return _row_blocks(text, "csv", 0, len(text), rows, lambda block, first: _csv_words(block))


def _blocks(text: str) -> list[Unit]:
    units: list[Unit] = []
    number, words, first, last = 1, 0, None, 0
    for start, end in _paragraphs(text, 0, len(text)):
        count = len(text[start:end].split())
        if words and words + count > BLOCK_WORDS:
            assert first is not None
            units.append(Unit(f"block={number}", first, last, words))
            number, words, first = number + 1, 0, None
        if first is None:
            first = start
        words += count
        last = end
    if first is not None:
        units.append(Unit(f"block={number}", first, last, words))
    return units


def _message(text: str) -> list[Unit]:
    start, end = _trim(text, 0, len(text))
    return [Unit("msg=1", start, end, len(text[start:end].split()))] if start < end else []


def _cut_parts(text: str, unit: Unit, *, heading: bool) -> list[Unit]:
    """A unit over ``PART_WORDS`` words, cut on paragraph boundaries into parts of ~``BLOCK_WORDS``."""
    parts: list[Unit] = []
    number, first, last = 1, None, unit.start
    for start, end in _paragraphs(text, unit.start, unit.end):
        size = len(text[first if first is not None else start : end].split())
        if first is not None and size > BLOCK_WORDS:
            parts.append(_part(text, unit, number, first, last, heading and number == 1))
            number, first = number + 1, None
        if first is None:
            first = start
        last = end
    if first is not None:
        parts.append(_part(text, unit, number, first, last, heading and number == 1))
    return parts or [unit]


def _part(text: str, unit: Unit, number: int, start: int, end: int, heading: bool) -> Unit:
    return Unit(
        f"{unit.locator},part={number}", start, end, body_words(text[start:end], heading=heading)
    )


def split_units(text: str, suffix: str) -> list[Unit]:
    """The native units of ``text`` for the format given by ``suffix`` (``.pdf``, ``.pptx``, ...)."""
    if not text.strip():
        return []
    units: list[Unit] | None
    heading = True
    if suffix == ".pptx":
        units = _slides(text)
    elif suffix == ".pdf" or suffix in IMAGE_SUFFIXES:
        units, heading = _pages(text), False
    elif suffix in (".docx", ".md", ".html", ".htm"):
        units = _sections(text)
    elif suffix in (".xlsx", ".xls"):
        units = _sheets(text)
    elif suffix == ".csv":
        units, heading = _csv(text), False
    elif suffix in (".eml", ".msg"):
        units, heading = _message(text), False
    else:
        units, heading = None, False
    units = units if units else _blocks(text)
    result: list[Unit] = []
    for unit in units:
        if unit.words > PART_WORDS:
            result += _cut_parts(text, unit, heading=heading)
        else:
            result.append(unit)
    return result


# -- merging and hashing --------------------------------------------------------------------------


@dataclass(frozen=True)
class _Merged:
    locator: str
    units: tuple[str, ...]
    start: int
    end: int


def merge_poor(units: list[Unit]) -> list[_Merged]:
    """Merge each poor unit into the next rich one (a trailing one into the previous rich one).

    A text with no rich unit gives one fragment that carries the last unit's locator.
    """
    rich = [i for i, unit in enumerate(units) if unit.words >= POOR_WORDS]
    if not units:
        return []
    carriers = rich or [len(units) - 1]
    groups: dict[int, list[int]] = {carrier: [carrier] for carrier in carriers}
    for index, unit in enumerate(units):
        if index in groups:
            continue
        later = [carrier for carrier in carriers if carrier > index]
        groups[later[0] if later else carriers[-1]].append(index)
    merged = []
    for carrier in carriers:
        members = sorted(groups[carrier])
        merged.append(
            _Merged(
                units[carrier].locator,
                tuple(units[i].locator for i in members),
                min(units[i].start for i in members),
                max(units[i].end for i in members),
            )
        )
    return merged


def text_hash(fragment_text: str) -> str:
    """``sha256:<hex>`` of the text without marker lines and with whitespace collapsed."""
    collapsed = " ".join(_SLIDE.sub("", fragment_text).split())
    return "sha256:" + hashlib.sha256(collapsed.encode("utf-8")).hexdigest()


def fragment_text(text: str, suffix: str, content_id: str = "") -> list[Fragment]:
    """The fragments of ``text`` (the whole text of a file whose name ends with ``suffix``)."""
    fragments = []
    for seq, merged in enumerate(merge_poor(split_units(text, suffix))):
        body = text[merged.start : merged.end]
        fragments.append(
            Fragment(
                f"{content_id}#{merged.locator}",
                seq,
                merged.locator,
                merged.units,
                merged.start,
                merged.end,
                text_hash(body),
                len(body),
                math.ceil(len(body) / 4),
            )
        )
    return fragments


# -- the cached entry point -----------------------------------------------------------------------


def _sidecar_path(kb: Any, content_id: str) -> Any:
    return _cache_path(kb, content_id).with_suffix(".fragments.json")


def _read_sidecar(path: Any, content_id: str, text: str) -> list[Fragment] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if data["fragmenter"] != FRAGMENTER or data["chars"] != len(text):
            return None
        return [
            Fragment(
                f"{content_id}#{row['locator']}",
                seq,
                row["locator"],
                tuple(row["units"]),
                row["start"],
                row["end"],
                row["text_hash"],
                row["chars"],
                row["tokens"],
            )
            for seq, row in enumerate(data["fragments"])
        ]
    except OSError, ValueError, KeyError, TypeError:
        return None


def _write_sidecar(path: Any, text: str, fragments: list[Fragment]) -> None:
    payload = {
        "v": 1,
        "fragmenter": FRAGMENTER,
        "chars": len(text),
        "fragments": [
            {
                "locator": f.locator,
                "units": list(f.units),
                "start": f.start,
                "end": f.end,
                "text_hash": f.text_hash,
                "chars": f.chars,
                "tokens": f.tokens,
            }
            for f in fragments
        ],
    }
    write_atomic(path, json.dumps(payload, ensure_ascii=False).encode("utf-8"))


def _write_records(
    kb: Any, lock: AbstractContextManager[Any], content_id: str, fragments: list[Fragment]
) -> None:
    existing = {
        row["fragment_id"]
        for row in kb.state.query(
            "SELECT fragment_id FROM fragments WHERE content_id = ?", (content_id,)
        )
    }
    if existing == {f.fragment_id for f in fragments} and _records_match(kb, fragments):
        return
    with lock:
        with kb.records.batch():
            for fragment in fragments:
                kb.records.upsert(
                    FRAGMENT_KIND,
                    fragment.fragment_id,
                    {
                        "seq": fragment.seq,
                        "locator": fragment.locator,
                        "units": list(fragment.units),
                        "text_hash": fragment.text_hash,
                        "chars": fragment.chars,
                        "tokens": fragment.tokens,
                        "fragmenter": FRAGMENTER,
                    },
                )
            for stale in existing - {f.fragment_id for f in fragments}:
                kb.records.tombstone(FRAGMENT_KIND, stale)
        path = kb.layout.file_for_id(FRAGMENT_KIND, content_id)
        kb.state.catch_up_file(kb.layout.relative(path))


def _records_match(kb: Any, fragments: list[Fragment]) -> bool:
    for fragment in fragments:
        record = kb.records.get(FRAGMENT_KIND, fragment.fragment_id)
        if record is None or record.get("text_hash") != fragment.text_hash:
            return False
        if record.get("fragmenter") != FRAGMENTER:
            return False
    return True


def content_fragments(
    kb: Any,
    content_id: str,
    lock: AbstractContextManager[Any],
    retry: bool = False,
) -> Fragmented | None:
    """The whole text of a content and its fragments, from the caches or by extracting a file.

    Return ``None`` when there is no text to give (see ``content_text``). The fragment records are
    written under ``lock`` unless the base is read-only; a re-fragmentation tombstones the records
    of fragments that are no longer produced.
    """
    cache = _cache_path(kb, content_id)
    sidecar = _sidecar_path(kb, content_id)
    row = kb.state.query(
        "SELECT path FROM documents WHERE content_id = ? ORDER BY missing_since IS NOT NULL, doc_id "
        "LIMIT 1",
        (content_id,),
    )
    name = row[0]["path"] if row else ""
    suffix = name[name.rfind(".") :].lower() if "." in name.rsplit("/", 1)[-1] else ""
    text: str | None = None
    if cache.is_file():
        cached = cache.read_text(encoding="utf-8")
        # A PDF cached by the whole-text reader of Phase 30-32 has no form feed: extract it again.
        if suffix != ".pdf" or "\f" in cached or not cached.strip():
            text = cached
    if text is None:
        text = extract_live(kb, content_id, lock, retry)
        if text is None:
            return None
    fragments = _read_sidecar(sidecar, content_id, text)
    if fragments is None:
        fragments = fragment_text(text, suffix, content_id)
        _write_sidecar(sidecar, text, fragments)
    result = Fragmented(text, fragments)
    if not kb.read_only:
        _write_records(kb, lock, content_id, fragments)
        pieces = [(f.locator, result.text_of(f), f.text_hash) for f in fragments]
        with lock, kb.state.transaction() as conn:
            search.index_fragments(conn, content_id, pieces)
    return result
