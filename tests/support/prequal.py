"""Builders for pre-qualification tests: Office documents, PDFs and e-mails made from bytes inside
the test (nothing is committed: a hostile or truncated file is built where it is used)."""

from __future__ import annotations

import io
import os
import zipfile
from collections.abc import Mapping
from pathlib import Path
from typing import BinaryIO
from xml.sax.saxutils import escape

_CORE_NS = (
    'xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
    'xmlns:dc="http://purl.org/dc/elements/1.1/" '
    'xmlns:dcterms="http://purl.org/dc/terms/" '
    'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"'
)


def core_xml(
    *,
    title: str | None = None,
    author: str | None = None,
    last_modified_by: str | None = None,
    created: str | None = None,
    modified: str | None = None,
) -> bytes:
    """A ``docProps/core.xml`` part. ``created`` and ``modified`` are written as given (a test
    passes ``2026-03-14T09:30:00Z``, or a form without the ``Z``, or junk)."""
    parts = []
    if title is not None:
        parts.append(f"<dc:title>{escape(title)}</dc:title>")
    if author is not None:
        parts.append(f"<dc:creator>{escape(author)}</dc:creator>")
    if last_modified_by is not None:
        parts.append(f"<cp:lastModifiedBy>{escape(last_modified_by)}</cp:lastModifiedBy>")
    if created is not None:
        parts.append(f'<dcterms:created xsi:type="dcterms:W3CDTF">{created}</dcterms:created>')
    if modified is not None:
        parts.append(f'<dcterms:modified xsi:type="dcterms:W3CDTF">{modified}</dcterms:modified>')
    head = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    return f"{head}<cp:coreProperties {_CORE_NS}>{''.join(parts)}</cp:coreProperties>".encode()


def ooxml_bytes(
    kind: str = "docx",
    *,
    core: bytes | None = None,
    members: Mapping[str, bytes] | None = None,
    **properties: str | None,
) -> bytes:
    """A small Office Open XML file (``docx``, ``xlsx`` or ``pptx``), the same bytes every time
    for the same arguments (so content ids are stable across runs). ``core`` replaces the
    generated core-properties part; ``members`` adds or replaces other parts. A ``None`` core
    (with no property) leaves the part out."""
    main = {"docx": "word/document.xml", "xlsx": "xl/workbook.xml", "pptx": "ppt/presentation.xml"}
    files: dict[str, bytes] = {
        "[Content_Types].xml": b'<?xml version="1.0"?><Types/>',
        "_rels/.rels": b'<?xml version="1.0"?><Relationships/>',
        main[kind]: b"<root/>",
    }
    if core is not None:
        files["docProps/core.xml"] = core
    elif properties:
        files["docProps/core.xml"] = core_xml(**properties)
    files.update(members or {})
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in files.items():  # a fixed timestamp: the same bytes on every run
            member = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            member.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(member, data)
    return buffer.getvalue()


def pdf_text(value: str | bytes) -> bytes:
    """A PDF string: literal for ASCII, UTF-16BE hex (with the BOM) for anything else, raw bytes
    as a literal."""
    if isinstance(value, bytes):
        return b"(" + value + b")"
    if value.isascii():
        escaped = value.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        return b"(" + escaped.encode("ascii") + b")"
    return b"<" + (b"\xfe\xff" + value.encode("utf-16-be")).hex().upper().encode() + b">"


def pdf_bytes(
    info: Mapping[str, str | bytes] | None = None,
    *,
    indirect: bool = False,
    extra_trailer: bytes = b"",
    junk_before: bytes = b"",
) -> bytes:
    """A one-page PDF with a correct cross-reference table and an Info dictionary.

    ``info`` maps Info keys (``Title``, ``Author``, ``CreationDate``...) to strings. With
    ``indirect`` every value is an indirect object (``/Title 6 0 R``), as some producers write.
    ``extra_trailer`` goes into the trailer dictionary (for example an ``/Encrypt`` entry);
    ``junk_before`` goes before the ``%PDF-`` header.
    """
    objects: list[bytes] = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] >>",
    ]
    trailer = b""
    if info is not None:
        entries = b""
        extras: list[bytes] = []
        for key, value in info.items():
            if indirect:
                number = 5 + len(extras)
                extras.append(pdf_text(value))
                entries += f"/{key} {number} 0 R ".encode()
            else:
                entries += f"/{key} ".encode() + pdf_text(value) + b" "
        objects.append(b"<< " + entries + b">>")
        objects.extend(extras)
        trailer = b"/Info 4 0 R "
    out = io.BytesIO()
    out.write(junk_before + b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(out.tell() - len(junk_before))
        out.write(f"{number} 0 obj\n".encode() + body + b"\nendobj\n")
    start = out.tell() - len(junk_before)
    out.write(f"xref\n0 {len(objects) + 1}\n".encode() + b"0000000000 65535 f \n")
    for offset in offsets:
        out.write(f"{offset:010d} 00000 n \n".encode())
    out.write(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R ".encode()
        + trailer
        + extra_trailer
        + f">>\nstartxref\n{start}\n%%EOF\n".encode()
    )
    return out.getvalue()


def eml_bytes(
    *,
    subject: str | None = None,
    sender: str | None = None,
    date: str | None = None,
    body: str = "Hello,\r\nsee you soon.\r\n",
    extra: Mapping[str, str] | None = None,
) -> bytes:
    """An RFC 5322 message (CRLF line ends). Header values are written as given."""
    lines = []
    if sender is not None:
        lines.append(f"From: {sender}")
    if subject is not None:
        lines.append(f"Subject: {subject}")
    if date is not None:
        lines.append(f"Date: {date}")
    for key, value in (extra or {}).items():
        lines.append(f"{key}: {value}")
    return ("\r\n".join(lines) + "\r\n\r\n" + body).encode("utf-8")


def write(path: Path, data: bytes, *, mtime: int = 1_500_000_000) -> Path:
    """Write bytes to ``path`` (parents created) with an old mtime, so the racy rule never
    applies."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    os.utime(path, (mtime, mtime))
    return path


def stream_of(data: bytes) -> BinaryIO:
    """A seekable binary stream over ``data`` (what ``Source.open`` returns, for the readers)."""
    return io.BytesIO(data)
