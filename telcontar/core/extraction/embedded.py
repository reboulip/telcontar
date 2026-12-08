"""Embedded metadata: what a file says about itself (L1 pre-qualification, MEC-03).

``read_embedded(stream, name)`` returns the raw facts of one file as a dict with the five keys
``title``, ``author``, ``created``, ``modified`` and ``last_modified_by`` (a value is a string or
``None``), or ``None`` when the file gives no fact. ``None`` covers every reason alike: an unknown
format, a file that is corrupt, encrypted or too large, a reader that failed, a file whose
properties are all empty. A reader never raises and never returns a half-parsed value: the caller
cannot tell these cases apart on purpose (marking a file ``failed`` is the job of the later text
extraction, not of this function).

The format comes from the first bytes of the file, not from its extension:

* ``PK\\x03\\x04`` is a ZIP. It is an Office Open XML document (docx, xlsx, pptx) when it holds
  ``docProps/core.xml``: ``dc:title``, ``dc:creator``, ``cp:lastModifiedBy``, ``dcterms:created``
  and ``dcterms:modified``. The member is read only if its declared size is at most 1 MiB, and an
  XML document with a DTD or entity declaration is refused (a core-properties part has neither).
* ``%PDF-`` is a PDF. The Info dictionary is read with ``pdfminer.six`` (imported on first use, to
  keep start-up fast): ``Title``, ``Author``, ``CreationDate``, ``ModDate``. A file larger than
  50 MiB is not parsed. PDF has no "last modified by": that key stays ``None``.
* An e-mail (``.eml``) has no magic number. It is read only if the name ends in ``.eml`` **and**
  the header block parses with at least one of ``Subject``, ``From`` and ``Date``: they give
  ``title``, ``author`` (the display name, else the address) and ``created``.

Dates are normalised to ``YYYY-MM-DDTHH:MM:SSZ`` (UTC). The parsers accept a missing ``Z``, an
offset, a missing time and the PDF forms ``D:YYYYMMDDHHmmSS+HH'mm'``; a date that does not parse is
dropped, not guessed. Text values are single-line, stripped of control characters and truncated to
``MAX_TEXT_CHARS`` (the files are hostile input; the records store the result as raw text).

Nothing here writes, and nothing here takes a lock: the caller opens the file and passes the
stream. No file content is logged.
"""

from __future__ import annotations

import logging
import os
import re
import unicodedata
import zipfile
import zlib
from datetime import UTC, datetime, timedelta
from email.parser import HeaderParser
from email.policy import default as default_policy
from email.utils import parsedate_to_datetime
from types import SimpleNamespace
from typing import Any, BinaryIO
from xml.etree import ElementTree

logger = logging.getLogger(__name__)

KEYS: tuple[str, ...] = ("title", "author", "created", "modified", "last_modified_by")
"""The keys of the dict ``read_embedded`` returns, in the order the records store them."""

Embedded = dict[str, str | None]

MAX_OOXML_MEMBER = 1024 * 1024
MAX_PDF_BYTES = 50 * 1024 * 1024
MAX_FLATE_OUT = 8 * 1024 * 1024
MAX_EML_HEADER_BYTES = 256 * 1024
MAX_TEXT_CHARS = 500

OOXML_CORE = "docProps/core.xml"
_ZIP_MAGIC = b"PK\x03\x04"
_PDF_MAGIC = b"%PDF-"
_PDF_HEAD = 1024  # the PDF header may follow some junk, but within the first KiB

_DROPPED_CATEGORIES = frozenset({"Cc", "Cs", "Co", "Cn"})
_OOXML_TAGS = {
    "title": "title",
    "creator": "author",
    "lastModifiedBy": "last_modified_by",
    "created": "created",
    "modified": "modified",
}
_MIN_YEAR = 1900


# -- text and dates --------------------------------------------------------------------------------


def clean_text(value: object) -> str | None:
    """A metadata value as one line of safe text, or ``None`` if nothing is left.

    Whitespace runs (including newlines and tabs) become one space; control characters, lone
    surrogates, private-use and unassigned code points are dropped (a lone surrogate would break
    the JSON records); the result is cut at ``MAX_TEXT_CHARS``.
    """
    if not isinstance(value, str):
        return None
    text = " ".join(value.split())  # first: tabs and newlines are control characters too
    kept = "".join(ch for ch in text if unicodedata.category(ch) not in _DROPPED_CATEGORIES)
    return " ".join(kept.split())[:MAX_TEXT_CHARS].strip() or None


def _utc_stamp(
    year: int, month: int, day: int, hour: int, minute: int, second: int, offset_minutes: int
) -> str | None:
    """``YYYY-MM-DDTHH:MM:SSZ`` of a local time with a UTC offset, or ``None`` if impossible."""
    if year < _MIN_YEAR:
        return None
    try:
        local = datetime(year, month, day, hour, minute, second, tzinfo=UTC)
        moment = local - timedelta(minutes=offset_minutes)
    except (ValueError, OverflowError):
        return None
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


_W3CDTF = re.compile(
    r"""^\s*(\d{4})(?:-(\d{2})(?:-(\d{2})
        (?:[Tt\ ](\d{2}):(\d{2})(?::(\d{2})(?:[.,]\d+)?)?)?)?)?
        \s*(?:([Zz])|([+-])(\d{2}):?(\d{2})?)?\s*$""",
    re.VERBOSE,
)


def parse_w3cdtf(text: str) -> str | None:
    """An Office (W3CDTF) timestamp as ``YYYY-MM-DDTHH:MM:SSZ``.

    ``2026-03-14T09:30:00Z``, ``2026-03-14T09:30:00``, ``2026-03-14T09:30+01:00``,
    ``2026-03-14`` (midnight) and ``2026-03`` are accepted. A time with no zone is UTC.
    """
    found = _W3CDTF.match(text)
    if found is None:
        return None
    year, month, day, hour, minute, second, _z, sign, off_hours, off_minutes = found.groups()
    offset = 0
    if sign:
        offset = int(off_hours) * 60 + int(off_minutes or 0)
        offset = -offset if sign == "-" else offset
    return _utc_stamp(
        int(year),
        int(month or 1),
        int(day or 1),
        int(hour or 0),
        int(minute or 0),
        int(second or 0),
        offset,
    )


_PDF_DATE = re.compile(
    r"""^\s*(?:D:)?(\d{4})(\d{2})?(\d{2})?(\d{2})?(\d{2})?(\d{2})?
        \s*(?:([Zz])|([+-])(\d{2})?(?:'?(\d{2})'?)?)?\s*$""",
    re.VERBOSE,
)


def parse_pdf_date(text: str) -> str | None:
    """A PDF date string (``D:YYYYMMDDHHmmSSOHH'mm'``, every part after the year optional) as
    ``YYYY-MM-DDTHH:MM:SSZ``. A missing zone is UTC; ``+01'00'``, ``+01'00``, ``+0100`` and
    ``Z`` are accepted."""
    found = _PDF_DATE.match(text)
    if found is None:
        return None
    year, month, day, hour, minute, second, _z, sign, off_hours, off_minutes = found.groups()
    offset = 0
    if sign:
        offset = int(off_hours or 0) * 60 + int(off_minutes or 0)
        offset = -offset if sign == "-" else offset
    return _utc_stamp(
        int(year),
        int(month or 1),
        int(day or 1),
        int(hour or 0),
        int(minute or 0),
        int(second or 0),
        offset,
    )


# -- the dispatcher ----------------------------------------------------------------------------------


def read_embedded(stream: BinaryIO, name: str = "") -> Embedded | None:
    """The embedded metadata of one file, or ``None`` (see the module docstring).

    ``stream`` is the open, seekable file; ``name`` is its file name, used only to recognise an
    ``.eml``. The stream is left open and at an unspecified position.
    """
    try:
        stream.seek(0, os.SEEK_END)
        size = stream.tell()
        stream.seek(0)
        head = stream.read(_PDF_HEAD)
        stream.seek(0)
        facts: Embedded | None = None
        if head.startswith(_ZIP_MAGIC):
            facts = _read_ooxml(stream)
        elif _PDF_MAGIC in head:
            facts = _read_pdf(stream, size)
        elif name.casefold().endswith(".eml"):
            facts = _read_eml(stream)
    except Exception as exc:  # hostile input: any failure means "no facts"
        logger.debug("no embedded facts: %s", type(exc).__name__)
        return None
    if facts is None or not any(facts.values()):
        return None
    return facts


def _facts(**values: str | None) -> Embedded:
    return {key: values.get(key) for key in KEYS}


# -- Office Open XML ---------------------------------------------------------------------------------


def _read_ooxml(stream: BinaryIO) -> Embedded | None:
    with zipfile.ZipFile(stream) as archive:
        try:
            info = archive.getinfo(OOXML_CORE)
        except KeyError:
            return None  # a ZIP, but not an Office document
        if info.file_size > MAX_OOXML_MEMBER:
            return None
        with archive.open(info) as member:
            data = member.read(MAX_OOXML_MEMBER + 1)
    if len(data) > MAX_OOXML_MEMBER or b"<!DOCTYPE" in data or b"<!ENTITY" in data:
        return None
    root = ElementTree.fromstring(data)
    found: dict[str, str | None] = {}
    for element in root:
        local = element.tag.rpartition("}")[2]
        key = _OOXML_TAGS.get(local)
        if key is None or key in found:
            continue
        text = clean_text(element.text or "")
        found[key] = parse_w3cdtf(text) if key in ("created", "modified") and text else text
    return _facts(**found)


OOXML_CUSTOM = "docProps/custom.xml"
_LABEL_NAME = re.compile(r"^MSIP_Label_[0-9A-Fa-f-]+_Name$")


def read_labels(stream: BinaryIO) -> str | None:
    """The Purview sensitivity label of an Office file (``MSIP_Label_<id>_Name``), or ``None``.

    Unlike ``read_embedded`` this raises when an Office file cannot be read (a bad ZIP, a custom
    part that is too large or not XML): the caller decides what an unreadable label means.
    A file that is not a ZIP, or has no custom part, has no label. PDF XMP is not read.
    """
    stream.seek(0)
    if not stream.read(len(_ZIP_MAGIC)).startswith(_ZIP_MAGIC):
        return None
    stream.seek(0)
    with zipfile.ZipFile(stream) as archive:
        try:
            info = archive.getinfo(OOXML_CUSTOM)
        except KeyError:
            return None
        if info.file_size > MAX_OOXML_MEMBER:
            raise ValueError("custom properties part is too large")
        with archive.open(info) as member:
            data = member.read(MAX_OOXML_MEMBER + 1)
    if b"<!DOCTYPE" in data or b"<!ENTITY" in data:
        raise ValueError("custom properties part has a DTD")
    root = ElementTree.fromstring(data)
    for element in root:
        if _LABEL_NAME.match(element.get("name", "")):
            value = clean_text("".join(element.itertext()))
            if value:
                return value
    return None


# -- PDF ---------------------------------------------------------------------------------------------


def _bounded_decompress(data: bytes) -> bytes:
    """``zlib.decompress`` with an output cap. A bad, truncated or oversized stream raises
    ``ValueError``, not ``zlib.error``, so pdfminer skips its byte-by-byte repair (quadratic)."""
    flate = zlib.decompressobj()
    try:
        out = flate.decompress(data, MAX_FLATE_OUT + 1)
    except zlib.error as exc:
        raise ValueError("bad flate stream") from exc
    if len(out) > MAX_FLATE_OUT or not flate.eof:
        raise ValueError("flate stream too large or truncated")
    return out


_BOUNDED_ZLIB = SimpleNamespace(
    decompress=_bounded_decompress, decompressobj=zlib.decompressobj, error=zlib.error
)


def _read_pdf(stream: BinaryIO, size: int) -> Embedded | None:
    if size > MAX_PDF_BYTES:
        return None
    from pdfminer import pdftypes  # lazy: start-up budget
    from pdfminer.pdfdocument import PDFDocument
    from pdfminer.pdfparser import PDFParser
    from pdfminer.pdftypes import resolve1
    from pdfminer.utils import decode_text

    # pdfminer has no output limit: a few KB of Flate can decode to gigabytes. Swap the module's
    # ``zlib`` for the bounded one (process-wide on purpose: a later text extraction is capped too).
    # shortcut: relies on pdftypes calling ``zlib.decompress`` by that name; the tests notice.
    vars(pdftypes)["zlib"] = _BOUNDED_ZLIB
    document = PDFDocument(PDFParser(stream))

    def text_of(key: str) -> str | None:
        for info in document.info:  # the newest trailer first
            value = resolve1(info.get(key))
            if isinstance(value, bytes):
                value = decode_text(value)
            text = clean_text(value)
            if text:
                return text
        return None

    created, modified = text_of("CreationDate"), text_of("ModDate")
    return _facts(
        title=text_of("Title"),
        author=text_of("Author"),
        created=parse_pdf_date(created) if created else None,
        modified=parse_pdf_date(modified) if modified else None,
    )


# -- e-mail ------------------------------------------------------------------------------------------


def _eml_author(message: Any) -> str | None:
    header = message.get("From")
    if header is None:
        return None
    for address in getattr(header, "addresses", ()):
        name = clean_text(address.display_name) or clean_text(address.addr_spec)
        if name:
            return name
    return clean_text(str(header))


def _eml_date(message: Any) -> str | None:
    raw = message.get("Date")
    if raw is None:
        return None
    try:
        moment = parsedate_to_datetime(str(raw))
    except (TypeError, ValueError, IndexError, OverflowError):
        return None
    if moment.tzinfo is None:  # "-0000": the zone is unknown, UTC is the best guess
        moment = moment.replace(tzinfo=UTC)
    local = moment.astimezone(UTC)
    return _utc_stamp(local.year, local.month, local.day, local.hour, local.minute, local.second, 0)


def _read_eml(stream: BinaryIO) -> Embedded | None:
    # Headers are ASCII with encoded words, but modern mailers write raw UTF-8 (RFC 6532): decode
    # here, with replacement characters for bytes that are not UTF-8, rather than let the parser
    # turn them into lone surrogates.
    text = stream.read(MAX_EML_HEADER_BYTES).decode("utf-8", errors="replace")
    message = HeaderParser(policy=default_policy).parsestr(text)
    subject = clean_text(str(message.get("Subject", "")))
    author = _eml_author(message)
    created = _eml_date(message)
    if not (subject or author or created):
        return None  # no header we know: not a mail
    return _facts(title=subject, author=author, created=created)
