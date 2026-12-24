"""Base identity sheet: the model and the renderer of the root ``README.md`` block (MEC-06, Q-12).

The sheet is a list of sections. ``render_block`` turns it into a block of Markdown fenced by two
marker comments; ``merge_readme`` puts that block into a README without touching the text around
it; ``read_back`` reads the block again and marks every section a person edited as ``confirmed``
with source ``human``. Nothing here writes a state file, runs a clock or has a caller: discovery
fills the sheet in Phase 34.

Settled choices:

* **Section slugs** are ``SECTION_NAMES`` (one per MEC-06 section). They live in the model:
  ``SheetSection`` rejects any other name and the renderer only walks ``sheet.sections``. The
  anchor of a section is ``<!-- tct:section NAME -->``. The text of a section is Markdown and
  carries its own heading, if the caller wants one.
* **Reserved strings.** A section text containing ``tct:begin``, ``tct:end`` or ``tct:section``
  cannot be rendered, so the model rejects it (``ValueError``).
* **Read-back.** Inside the block, lines before the first anchor are ignored. A line that is not an
  anchor belongs to the section above it, so a person can add a paragraph. A duplicate anchor, an
  anchor of an unknown section, or any other line that mentions ``tct:section`` makes the block
  damaged: ``read_back`` returns ``None``. It never guesses. A section with no anchor means "no
  change". A section whose normalised text (``\\n`` line ends, no outer blank space) differs from
  the rendered one takes the person's text and becomes ``confirmed``, source ``human``, producer
  ``human``; its ``at`` stays the sheet's, because the caller stamps the time. Untouched sections
  keep their status.
* **Markers.** The begin marker is ``BEGIN_MARKER``, the end marker ``END_MARKER``. A line is a
  begin marker when it starts (after blank space) with ``<!-- tct:begin``, so a reworded marker
  still counts. The end marker is read the same way with ``<!-- tct:end``. ``merge_readme``
  writes the canonical text back.
* **Damaged markers.** Missing, duplicated or out-of-order markers make ``merge_readme`` and
  ``read_back`` return ``None``; the caller then must not touch the file.
* **Bytes.** ``read_readme`` reads bytes and decodes them as UTF-8 without any newline
  translation; a leading BOM stays in the text, outside the block. A file that is not valid UTF-8
  gives ``None`` (so does a missing file: a caller that must tell the two apart checks
  ``path.exists()`` first and never overwrites a file it could not decode). ``merge_readme``
  keeps the text outside the markers byte for byte and renders the block with the line ending of
  the begin marker line (CRLF or LF). A new file is the block and one final newline.
* **Time.** ``at`` is a plain ISO string given by the caller.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Literal, Self

from pydantic import Field, field_validator, model_validator

from telcontar.core.provenance import FieldSource, StoredModel
from telcontar.core.repository.jsonl import atomic_replace

SECTION_NAMES: tuple[str, ...] = (
    "theme_domain",
    "purpose",
    "audience",
    "scope",
    "organisation",
    "naming",
    "profile",
    "key_concepts",
    "main_actors",
    "reference_documents",
)
"""Stable slugs of the MEC-06 sections, in rendering order."""

BEGIN_MARKER = (
    "<!-- tct:begin generated — edits inside this block are read back as confirmations -->"
)
END_MARKER = "<!-- tct:end -->"
_BEGIN_PREFIX = "<!-- tct:begin"
_END_PREFIX = "<!-- tct:end"
_ANCHOR = re.compile(r"<!-- tct:section ([a-z_]+) -->")
_RESERVED = ("tct:begin", "tct:end", "tct:section")
HYPOTHESIS_LINE = "_(hypothesis)_"
"""Written under the anchor of a section nobody confirmed yet. ``read_back`` skips this exact line
when it is the first line of a section, so it is never read as an edit."""
_LINE = re.compile(r"[^\n]*\n|[^\n]+")


def _normalise(text: str) -> str:
    return text.replace("\r\n", "\n").strip()


class SheetSection(StoredModel):
    """One section of the sheet: Markdown ``text`` and its provenance."""

    name: str
    text: str
    status: Literal["hypothesis", "confirmed"] = "hypothesis"
    source: FieldSource
    producer: str = Field(min_length=1)
    at: str

    @field_validator("name")
    @classmethod
    def _known_name(cls, value: str) -> str:
        if value not in SECTION_NAMES:
            raise ValueError(f"unknown identity sheet section {value!r}")
        return value

    @field_validator("text")
    @classmethod
    def _text_is_renderable(cls, value: str) -> str:
        if any(reserved in value for reserved in _RESERVED):
            raise ValueError("a section text cannot contain a tct: marker")
        return _normalise(value)


class IdentitySheet(StoredModel):
    """The sections of the sheet, in rendering order, one per name."""

    sections: list[SheetSection] = Field(default_factory=list)

    @model_validator(mode="after")
    def _names_are_unique(self) -> Self:
        names = [section.name for section in self.sections]
        if len(set(names)) != len(names):
            raise ValueError("a section appears twice in the identity sheet")
        return self


def render_block(sheet: IdentitySheet, newline: str = "\n") -> str:
    """The marked block, without a final line ending."""
    lines = [BEGIN_MARKER]
    for section in sheet.sections:
        lines.append(f"<!-- tct:section {section.name} -->")
        if section.status == "hypothesis":
            lines.append(HYPOTHESIS_LINE)
        if section.text:
            lines.extend(section.text.split("\n"))
        lines.append("")
    lines.append(END_MARKER)
    return newline.join(lines)


def _split(text: str) -> list[str]:
    """Lines with their line ends (only ``\\n`` ends a line, so joining gives the text back)."""
    return _LINE.findall(text)


def _locate(lines: list[str]) -> tuple[int, int] | None:
    """Indexes of the one begin line and the one end line after it, else ``None``."""
    begins = [i for i, line in enumerate(lines) if line.strip().startswith(_BEGIN_PREFIX)]
    ends = [i for i, line in enumerate(lines) if line.strip().startswith(_END_PREFIX)]
    if len(begins) != 1 or len(ends) != 1 or begins[0] >= ends[0]:
        return None
    return begins[0], ends[0]


def marker_state(text: str) -> Literal["none", "clean", "damaged"]:
    """No marker line at all, exactly one clean pair, or anything else."""
    lines = _split(text)
    if _locate(lines) is not None:
        return "clean"
    marked = any(line.strip().startswith((_BEGIN_PREFIX, _END_PREFIX)) for line in lines)
    return "damaged" if marked else "none"


def merge_readme(existing_text: str | None, sheet: IdentitySheet) -> str | None:
    """The README with its block replaced; ``None`` if the markers are not exactly one clean pair.

    Text outside the markers is returned unchanged. With ``existing_text`` ``None`` the result is
    a new file holding the block.
    """
    if existing_text is None:
        return render_block(sheet) + "\n"
    lines = _split(existing_text)
    found = _locate(lines)
    if found is None:
        return None
    begin, end = found
    newline = "\r\n" if lines[begin].endswith("\r\n") else "\n"
    tail = lines[end][len(lines[end].rstrip("\r\n")) :]  # the end line's own line ending
    block = render_block(sheet, newline)
    return "".join(lines[:begin]) + block + tail + "".join(lines[end + 1 :])


def read_back(existing_text: str, sheet: IdentitySheet) -> IdentitySheet | None:
    """``sheet`` with the person's edits applied; ``None`` if the block is damaged."""
    lines = _split(existing_text)
    found = _locate(lines)
    if found is None:
        return None
    known = {section.name for section in sheet.sections}
    bodies: dict[str, list[str]] = {}
    current: list[str] | None = None
    first = False  # the first line under an anchor may be the hypothesis line
    for line in lines[found[0] + 1 : found[1]]:
        stripped = line.strip()
        match = _ANCHOR.fullmatch(stripped)
        if match is not None:
            name = match.group(1)
            if name not in known or name in bodies:
                return None
            current = bodies[name] = []
            first = True
        elif "tct:section" in stripped:
            return None
        elif current is not None:
            if first and stripped == HYPOTHESIS_LINE:
                first = False
                continue
            first = False
            current.append(line)
    updated = []
    for section in sheet.sections:
        body = _normalise("".join(bodies[section.name])) if section.name in bodies else None
        if body is None or body == section.text:
            updated.append(section)
            continue
        try:
            updated.append(
                SheetSection.model_validate(
                    {
                        **section.model_dump(),
                        "text": body,
                        "status": "confirmed",
                        "source": FieldSource.human,
                        "producer": "human",
                    }
                )
            )
        except ValueError:  # the edit holds a reserved marker string
            return None
    return IdentitySheet(**{**sheet.model_dump(), "sections": updated})


def read_readme(path: Path) -> str | None:
    """The README text (BOM and line ends untouched); ``None`` if absent, unreadable or not UTF-8."""
    try:
        return path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError):  # absent, a folder, unreadable, or not UTF-8
        return None


def write_readme(path: Path, text: str, temp_dir: Path) -> None:
    """Replace the README atomically with UTF-8 text, without any newline translation.

    The temporary file lives in ``temp_dir`` (inside ``.tct/``), never next to the README: the
    user's folder never holds a half-written file the watcher could pick up.
    """
    temp_dir.mkdir(parents=True, exist_ok=True)
    temporary = temp_dir / f"readme-{os.getpid()}.tmp"
    with temporary.open("wb") as handle:
        handle.write(text.encode("utf-8"))
        handle.flush()
        os.fsync(handle.fileno())
    atomic_replace(temporary, path)
