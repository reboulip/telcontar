"""Whole-document text extraction (AE3): a file's bytes in, plain text out, cached by content id.

``extract(stream, name, max_bytes, timeout)`` returns the text of one file or raises
``ExtractionFailed`` with one reason:

* ``encrypted``: a password is needed (an encrypted Office file is an OLE container with an OOXML
  suffix; a PDF the converter refused and that holds ``/Encrypt``).
* ``corrupt``: the bytes do not parse (a broken ZIP, a PDF that fails without ``/Encrypt``, a
  converter that raised, an OOXML suffix over bytes that are neither ZIP nor OLE).
* ``too_large``: more than ``max_bytes``.
* ``suspicious_archive``: an archive entry with an extreme compression ratio (a zip bomb).
* ``timeout``: the parse took more than ``timeout`` seconds.
* ``unsupported``: no converter handles the format (or its optional dependency is missing).

An empty text is a valid result, not a failure (a scanned PDF has no text layer).

Routing is by suffix: ``.txt``, ``.md`` and ``.csv`` are decoded as UTF-8 (a BOM is accepted, bad
bytes become U+FFFD); ``.eml`` goes through the standard ``email`` package (headers and the plain
body; attachments are out of scope and not read); ``.msg`` goes through ``extract_msg``; every
other format goes through ``_convert``, the only place that touches markitdown. markitdown,
``extract_msg`` and ``pdfminer`` are imported on first use, never at import time: they are heavy
and markitdown pulls onnxruntime, which is missing on Windows ARM64.

``content_text(kb, content_id, lock)`` is the cached entry point: the text goes to
``<local dir>/cache/text/<hex[:2]>/<hex>.txt`` (hex digest, not ``sha256:<hex>``: ``:`` is illegal
in a Windows file name). The cache is never pruned, only written with ``write_atomic``. A file is
hashed again before its text is cached, so a file that changed since the scan never poisons the
cache and never marks the content ``failed``. The ``failed`` marker is set for every reason except
``timeout`` (transient) and is cleared by a successful ``retry``. No product code calls this module
yet (library only in Phase 30); no file content is logged.
"""

from __future__ import annotations

import functools
import io
import logging
import threading
import zipfile
from collections.abc import Callable
from contextlib import AbstractContextManager
from email import policy
from email.parser import BytesParser
from typing import Any, BinaryIO, cast

from telcontar.core.documents import ContentRepository
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.ids import hash_stream, is_content_id
from telcontar.core.repository.jsonl import write_atomic

logger = logging.getLogger(__name__)

ENCRYPTED = "encrypted"
CORRUPT = "corrupt"
TOO_LARGE = "too_large"
SUSPICIOUS_ARCHIVE = "suspicious_archive"
TIMEOUT = "timeout"
UNSUPPORTED = "unsupported"

MARKED_REASONS = frozenset({ENCRYPTED, CORRUPT, TOO_LARGE, SUSPICIOUS_ARCHIVE, UNSUPPORTED})
"""The reasons that set the ``failed`` marker. ``timeout`` does not: it may pass on a quieter run."""

DEFAULT_MAX_BYTES = 200_000_000
DEFAULT_TIMEOUT = 30.0

TEXT_SUFFIXES = frozenset({".txt", ".md", ".csv"})
OOXML_SUFFIXES = frozenset({".docx", ".xlsx", ".pptx"})
ARCHIVE_SUFFIXES = OOXML_SUFFIXES | {".zip"}
OLE_MAGIC = bytes.fromhex("d0cf11e0a1b11ae1")
ZIP_MAGIC = b"PK\x03\x04"
MAX_ZIP_RATIO = 100
ZIP_RATIO_MIN_UNCOMPRESSED_BYTES = 10_000_000
"""Below this size even a huge ratio is unremarkable (a few bytes of repeated whitespace)."""

_CHUNK = 1024 * 1024


class ExtractionFailed(Exception):
    """The text of a file cannot be extracted. ``reason`` is one of the constants above."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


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
    if suffix in ARCHIVE_SUFFIXES:
        _check_archive(stream)
        stream.seek(0)
    return _with_timeout(lambda: _parse(stream, suffix), timeout)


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


def _with_timeout(work: Callable[[], str], timeout: float) -> str:
    # shortcut: a daemon thread cannot be killed, so a hung parse keeps running (and keeps its
    # memory) after the timeout; upgrade to a worker process if hung parses show up in practice.
    outcome: dict[str, Any] = {}

    def target() -> None:
        try:
            outcome["text"] = work()
        except BaseException as exc:  # handed to the caller's thread, never printed here
            outcome["error"] = exc

    thread = threading.Thread(target=target, name="tct-extract", daemon=True)
    thread.start()
    thread.join(timeout)
    if thread.is_alive():
        raise ExtractionFailed(TIMEOUT)
    if "error" in outcome:
        raise outcome["error"]
    return str(outcome["text"])


def _parse(stream: BinaryIO, suffix: str) -> str:
    try:
        if suffix in TEXT_SUFFIXES:
            return stream.read().decode("utf-8-sig", errors="replace")
        if suffix == ".eml":
            return _eml_text(stream)
        if suffix == ".msg":
            return _msg_text(stream)
        if suffix == ".pdf":
            return _pdf_text(stream)
        return _convert(stream, suffix)
    except (ExtractionFailed, TctError):
        raise
    except Exception as exc:
        if suffix == ".pdf" and _holds_encrypt(stream):
            raise ExtractionFailed(ENCRYPTED) from exc
        raise ExtractionFailed(CORRUPT) from exc


def _holds_encrypt(stream: BinaryIO) -> bool:
    """True if ``/Encrypt`` appears anywhere in the stream (read in blocks, nothing kept)."""
    stream.seek(0)
    tail = b""
    while block := stream.read(_CHUNK):
        if b"/Encrypt" in tail + block:
            return True
        tail = block[-8:]
    return False


def _eml_text(stream: BinaryIO) -> str:
    message = BytesParser(policy=policy.default).parse(stream)
    lines = [
        f"{key}: {message[key]}"
        for key in ("From", "To", "Cc", "Bcc", "Date", "Subject")
        if message[key]
    ]
    body = message.get_body(preferencelist=("plain",))
    return "\n".join(lines) + "\n\n" + (body.get_content() if body is not None else "")


def _msg_text(stream: BinaryIO) -> str:
    import extract_msg  # lazy: heavy

    msg: Any = extract_msg.openMsg(stream)
    try:
        lines = [f"From: {msg.sender or ''}", f"To: {msg.to or ''}"]
        lines += [
            f"{label}: {value}" for label, value in (("Cc", msg.cc), ("Bcc", msg.bcc)) if value
        ]
        lines += [f"Date: {msg.date or ''}", f"Subject: {msg.subject or ''}"]
        return "\n".join(lines) + "\n\n" + (msg.body or "")
    finally:
        msg.close()


def _pdf_text(stream: BinaryIO) -> str:
    """The text of a PDF with one form feed after each page (empty pages included), so the page
    numbers of the fragments stay absolute. markitdown drops the page breaks of some PDFs, so this
    format does not go through it. A PDF with no text on any page gives ``""``."""
    from pdfminer.high_level import extract_text  # lazy: heavy

    text = extract_text(cast(Any, stream))
    return text if text.strip() else ""


@functools.cache
def _markitdown() -> Any:
    from markitdown import MarkItDown  # lazy: heavy, absent on Windows ARM64 wheels

    return MarkItDown()


def _convert(stream: BinaryIO, suffix: str) -> str:
    """The only door to markitdown: the text of a PDF, Office or other file. Raise
    ``ExtractionFailed("unsupported")`` when no converter takes the format; let any other error
    through (the caller turns it into ``corrupt`` or ``encrypted``)."""
    try:
        from markitdown import StreamInfo
        from markitdown._exceptions import MissingDependencyException, UnsupportedFormatException
    except ImportError as exc:  # a broken install must not turn every document into "corrupt"
        raise TctError(
            ErrorCode.internal,
            f"the text extractor cannot be loaded: {exc}",
            "reinstall telcontar (uv tool install --reinstall telcontar)",
        ) from exc

    try:
        return str(
            _markitdown()
            .convert_stream(stream, stream_info=StreamInfo(extension=suffix))
            .text_content
        )
    except (UnsupportedFormatException, MissingDependencyException) as exc:
        raise ExtractionFailed(UNSUPPORTED) from exc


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
    if record is None or (record.markers.failed is not None and not retry):
        return None
    rows = kb.state.query(
        "SELECT path FROM documents WHERE content_id = ? AND missing_since IS NULL AND ignored = 0 "
        "ORDER BY doc_id",
        (content_id,),
    )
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
                with lock:
                    with kb.records.batch():
                        contents.set_failed(content_id, failure.reason)
                    kb.records.sync()
            return None
        except (OSError, TctError):
            continue
        data = text.replace("\r\n", "\n").replace("\r", "\n").encode("utf-8", errors="replace")
        text = data.decode("utf-8")
        write_atomic(cache, data)
        if record.markers.failed is not None and not kb.read_only:
            with lock:
                with kb.records.batch():
                    contents.set_failed(content_id, None)
                kb.records.sync()
        return text
    return None
