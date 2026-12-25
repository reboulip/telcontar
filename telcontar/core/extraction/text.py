"""Whole-document text extraction (AE3): a file's bytes in, plain text out, cached by content id.

``extract(stream, name, max_bytes, timeout)`` returns the text of one file or raises
``ExtractionFailed`` with one reason:

* ``encrypted``: a password is needed (an encrypted Office file is an OLE container with an OOXML
  suffix).
* ``corrupt``: the bytes do not parse (a broken ZIP, a parser that raised or crashed, an OOXML
  suffix over bytes that are neither ZIP nor OLE).
* ``too_large``: more than ``max_bytes``.
* ``suspicious_archive``: an archive entry with an extreme compression ratio (a zip bomb).
* ``timeout``: the parse took more than ``timeout`` seconds.
* ``unsupported``: no reader handles the format.

An empty text is a valid result, not a failure (a scanned PDF has no text layer).

``.txt``, ``.md`` and ``.csv`` are decoded here as UTF-8 (a BOM is accepted, bad bytes become U+FFFD).
Every other format is read by ``formats.py`` in the reader process (``process.py``): these files are
hostile input for the parsers, which are partly C and C++ code. No parser is imported here.

``content_text(kb, content_id, lock)`` is the cached entry point: the text goes to
``<local dir>/cache/text/<hex[:2]>/<hex>.txt`` (hex digest, not ``sha256:<hex>``: ``:`` is illegal
in a Windows file name). The cache is never pruned, only written with ``write_atomic``. A file is
hashed again before its text is cached, so a file that changed since the scan never poisons the
cache and never marks the content ``failed``. The ``failed`` marker is set for every reason except
``timeout`` (transient) and is cleared by a successful ``retry``. No file content is logged.
"""

from __future__ import annotations

import io
import logging
import zipfile
from contextlib import AbstractContextManager
from typing import Any, BinaryIO

from telcontar.core.documents import ContentRepository
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.extraction import process
from telcontar.core.extraction.formats import (
    CORRUPT,
    ENCRYPTED,
    IMAGE_SUFFIXES,
    UNSUPPORTED,
    ExtractionFailed,
)
from telcontar.core.ids import hash_stream, is_content_id
from telcontar.core.repository.jsonl import write_atomic

logger = logging.getLogger(__name__)

TOO_LARGE = "too_large"
SUSPICIOUS_ARCHIVE = "suspicious_archive"

MARKED_REASONS = frozenset({ENCRYPTED, CORRUPT, TOO_LARGE, SUSPICIOUS_ARCHIVE, UNSUPPORTED})
"""The reasons that set the ``failed`` marker. ``timeout`` does not: it may pass on a quieter run."""

DEFAULT_MAX_BYTES = 200_000_000
DEFAULT_TIMEOUT = 30.0

TEXT_SUFFIXES = frozenset({".txt", ".md", ".csv"})
OOXML_SUFFIXES = frozenset({".docx", ".xlsx", ".pptx"})
OLE_MAGIC = bytes.fromhex("d0cf11e0a1b11ae1")
ZIP_MAGIC = b"PK\x03\x04"
MAX_ZIP_RATIO = 100
ZIP_RATIO_MIN_UNCOMPRESSED_BYTES = 10_000_000
"""Below this size even a huge ratio is unremarkable (a few bytes of repeated whitespace)."""


# -- extract ---------------------------------------------------------------------------------------


def extract(
    stream: BinaryIO,
    name: str,
    max_bytes: int = DEFAULT_MAX_BYTES,
    timeout: float = DEFAULT_TIMEOUT,
) -> str:
    """The plain text of the file in ``stream`` (a seekable binary stream at its start).

    ``name`` gives the format through its suffix. Raise ``ExtractionFailed`` (see the module
    docstring). The text is whole: nothing is truncated here.
    """
    suffix = _suffix(name)
    length = stream.seek(0, io.SEEK_END)
    if length > max_bytes:
        raise ExtractionFailed(TOO_LARGE)
    stream.seek(0)
    head = stream.read(8)
    stream.seek(0)
    if suffix in OOXML_SUFFIXES and head.startswith(OLE_MAGIC):
        raise ExtractionFailed(ENCRYPTED)
    if suffix in OOXML_SUFFIXES and not head.startswith(ZIP_MAGIC):
        raise ExtractionFailed(CORRUPT)
    if suffix in TEXT_SUFFIXES:
        return stream.read().decode("utf-8-sig", errors="replace")
    if suffix == ".zip" or head.startswith(ZIP_MAGIC):
        _check_archive(stream)
    return process.read_text(stream, suffix, timeout)


def _suffix(name: str) -> str:
    base = name.replace("\\", "/").rpartition("/")[2]
    dot = base.rfind(".")
    return base[dot:].lower() if dot > 0 else ""


def _check_archive(stream: BinaryIO) -> None:
    try:
        with zipfile.ZipFile(stream) as archive:
            for info in archive.infolist():
                if (
                    info.file_size >= ZIP_RATIO_MIN_UNCOMPRESSED_BYTES
                    and info.compress_size > 0
                    and info.file_size / info.compress_size > MAX_ZIP_RATIO
                ):
                    raise ExtractionFailed(SUSPICIOUS_ARCHIVE)
    except zipfile.BadZipFile as exc:
        raise ExtractionFailed(CORRUPT) from exc


# -- cache -----------------------------------------------------------------------------------------


def _cache_path(kb: Any, content_id: str) -> Any:
    if not is_content_id(content_id):
        raise TctError(ErrorCode.invalid_argument, f"not a content id: {content_id!r}")
    digest = content_id.removeprefix("sha256:")
    return kb.local_dir / "cache" / "text" / digest[:2] / f"{digest}.txt"


def content_text(
    kb: Any,
    content_id: str,
    lock: AbstractContextManager[Any],
    retry: bool = False,
) -> str | None:
    """The whole text of a content, from the cache or by extracting it from one of its files.

    Return ``None`` when there is no text to give: the content is unknown, it carries a ``failed``
    marker and ``retry`` is False, no live file of it matches its hash (changed since the scan:
    nothing is cached or marked), or extraction failed. A permanent failure sets the ``failed``
    marker (see ``MARKED_REASONS``) under ``lock``; a successful ``retry`` clears it. An empty text
    is returned as ``""`` and cached like any other.
    """
    cache = _cache_path(kb, content_id)
    if cache.is_file():
        return cache.read_text(encoding="utf-8")
    return extract_live(kb, content_id, lock, retry)


def extract_live(
    kb: Any,
    content_id: str,
    lock: AbstractContextManager[Any],
    retry: bool = False,
) -> str | None:
    """Extract the text of a content from one of its live files, cache it and return it.

    The rules of ``content_text`` apply (``None`` for an unknown, failed or changed content). The
    text is cached with ``\\n`` line ends and no lone surrogate, so the first answer and every
    later read of the cache are the same string and the same offsets.
    """
    cache = _cache_path(kb, content_id)
    contents = ContentRepository(kb.records, clock=kb.clock)
    record = contents.get(content_id)
    if record is None:
        return None
    rows = kb.state.query(
        "SELECT path FROM documents WHERE content_id = ? AND missing_since IS NULL AND ignored = 0 "
        "ORDER BY doc_id",
        (content_id,),
    )
    if record.markers.failed is not None and not retry:
        # Before 2.3.0 a TIFF was "unsupported": it is an image with no text layer now.
        known = record.markers.failed.reason == UNSUPPORTED and rows
        if not known or _suffix(rows[0]["path"]) not in IMAGE_SUFFIXES:
            return None
    for row in rows:
        try:
            with kb.source().open(row["path"]) as stream:
                if f"sha256:{hash_stream(stream)}" != content_id:
                    logger.warning("a file of content %s changed since it was hashed", content_id)
                    continue
                stream.seek(0)
                text = extract(stream, row["path"])
        except ExtractionFailed as failure:
            if failure.reason in MARKED_REASONS and not kb.read_only:
                _mark(kb, contents, lock, content_id, failure.reason)
            return None
        except OSError, TctError:
            continue
        data = text.replace("\r\n", "\n").replace("\r", "\n").encode("utf-8", errors="replace")
        text = data.decode("utf-8")
        write_atomic(cache, data)
        if record.markers.failed is not None and not kb.read_only:
            _mark(kb, contents, lock, content_id, None)
        return text
    return None


def _mark(
    kb: Any,
    contents: ContentRepository,
    lock: AbstractContextManager[Any],
    content_id: str,
    reason: str | None,
) -> None:
    """Set or clear the ``failed`` marker, on disk and in the projection."""
    with lock:
        contents.set_failed(content_id, reason)
        kb.records.sync()
        path = kb.layout.file_for_id("content", content_id)
        kb.state.catch_up_file(kb.layout.relative(path))
