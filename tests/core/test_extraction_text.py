"""Whole-document text extraction: routing, each failure reason, the cache, and lazy imports."""

from __future__ import annotations

import hashlib
import io
import subprocess
import sys
import time
import zipfile
from collections.abc import AsyncIterator
from pathlib import Path
from typing import BinaryIO

import pytest

from telcontar.core.client import InProcessClient
from telcontar.core.documents import ContentRepository
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.state import scan
from telcontar.core.extraction import formats, process
from telcontar.core.extraction import text as text_module
from telcontar.core.extraction.text import (
    ExtractionFailed,
    content_text,
    extract,
)
from telcontar.core.repository.base import KnowledgeBase
from tests.support.prequal import eml_bytes, ooxml_bytes, pdf_bytes, write
from tests.support.scan import base_of, open_client, scan_result, start

REPO = Path(__file__).resolve().parents[2]
PROTECTED = REPO / "benchmarks" / "corpusgen" / "assets" / "protected"


def run(data: bytes, name: str, **options: float) -> str:
    return extract(io.BytesIO(data), name, **options)  # type: ignore[arg-type]


def reason_of(data: bytes, name: str, **options: float) -> str:
    with pytest.raises(ExtractionFailed) as caught:
        run(data, name, **options)
    return caught.value.reason


def zip_with_big_ratio() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("zeros.bin", bytes(12_000_000))
    return buffer.getvalue()


# -- routing ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["a.txt", "a.md", "dir/A.CSV"])
def test_text_formats_are_decoded_as_utf8_with_a_bom_accepted(name: str) -> None:
    assert run("﻿café, 1\n".encode(), name) == "café, 1\n"


def test_bad_utf8_bytes_become_replacement_characters() -> None:
    assert run(b"ok \xff\xfe end", "a.txt") == "ok �� end"


def test_an_empty_file_gives_an_empty_text_not_a_failure() -> None:
    assert run(b"", "a.txt") == ""


def test_an_eml_gives_its_headers_and_its_plain_body() -> None:
    data = eml_bytes(
        subject="Plan", sender="ada@example.org", date="Sat, 14 Mar 2026 09:30:00 +0000"
    )
    result = run(data, "mail.eml")
    assert result.startswith(
        "From: ada@example.org\nDate: Sat, 14 Mar 2026 09:30:00 +0000\nSubject: Plan\n\n"
    )
    assert "see you soon." in result


def test_a_msg_goes_through_extract_msg(monkeypatch: pytest.MonkeyPatch) -> None:
    class Fake:
        sender, to, cc, bcc, date, subject, body = "a@x", "b@x", "", None, "d", "s", "text"
        closed = False

        def close(self) -> None:
            Fake.closed = True

    monkeypatch.setitem(sys.modules, "extract_msg", type(sys)("extract_msg"))
    monkeypatch.setattr(sys.modules["extract_msg"], "openMsg", lambda stream: Fake(), raising=False)
    text = formats.read(io.BytesIO(b"x"), ".msg")  # in this process: the fake is only here
    assert text == "From: a@x\nTo: b@x\nDate: d\nSubject: s\n\ntext"
    assert Fake.closed


def test_a_broken_msg_is_corrupt() -> None:
    assert reason_of(b"not an OLE file", "m.msg") == "corrupt"


def test_an_html_page_keeps_its_structure() -> None:
    page = (
        "<html><head><title>no</title><script>no()</script></head><body><h1>Été\n 1</h1><p>One "
        "<b>big</b>\n word</p><ul><li>a<li>b</ul><table><tr><th>A</th><th>B</th></tr>"
        "<tr><td>1</td><td>2</td></tr></table></body></html>"
    )
    expected = "# Été 1\n\nOne big word\n\n* a\n\n* b\n\n| A | B |\n| 1 | 2 |"
    assert run(page.encode(), "page.html") == expected
    assert run(b'<meta charset="iso-8859-1"><p>\xe9t\xe9</p>', "old.html") == "été"


def test_other_text_files_are_read_whatever_their_encoding() -> None:
    assert run('{"a": "é"}'.encode(), "a.json") == '{"a": "é"}'
    assert run("été €".encode("cp1252"), "a.log") == "été €"
    assert run("<a>é</a>".encode("utf-16"), "a.xml") == "<a>é</a>"


def test_an_archive_gives_the_text_of_the_files_it_can_read() -> None:
    inner, outer = io.BytesIO(), io.BytesIO()
    with zipfile.ZipFile(inner, "w") as archive:
        archive.writestr("deep.txt", "not opened")
    with zipfile.ZipFile(outer, "w") as archive:
        archive.writestr("in/a.txt", "hello")
        archive.writestr("bad.docx", "not a zip")
        archive.writestr("inner.zip", inner.getvalue())
    assert run(outer.getvalue(), "a.zip") == "## File: in/a.txt\n\nhello"
    assert reason_of(outer.getvalue(), "a.odt") == "unsupported"


def test_an_image_has_no_text_and_is_not_a_failure() -> None:
    assert run(b"\x89PNG\r\n\x1a\n\x00", "a.png") == ""


def test_a_format_nobody_converts_is_unsupported() -> None:
    assert reason_of(bytes(range(256)) * 4, "a.xyz") == "unsupported"


# -- failure reasons -------------------------------------------------------------------------------


def test_a_file_over_the_limit_is_too_large() -> None:
    assert reason_of(b"x" * 11, "a.txt", max_bytes=10) == "too_large"
    assert run(b"x" * 10, "a.txt", max_bytes=10) == "x" * 10


def test_a_zip_bomb_is_a_suspicious_archive() -> None:
    assert reason_of(zip_with_big_ratio(), "bomb.zip") == "suspicious_archive"
    assert reason_of(zip_with_big_ratio(), "bomb.docx") == "suspicious_archive"


def test_ooxml_over_an_ole_container_is_encrypted() -> None:
    assert reason_of(bytes.fromhex("d0cf11e0a1b11ae1") + bytes(600), "a.docx") == "encrypted"


@pytest.mark.parametrize("name", ["a1.docx", "a3.xlsx", "a4.pptx", "a5.docx", "a2.pdf", "a6.pdf"])
def test_the_frozen_protected_assets_are_encrypted(name: str) -> None:
    assert reason_of((PROTECTED / name).read_bytes(), name) == "encrypted"


@pytest.mark.parametrize("name", ["a.docx", "a.xlsx", "a.pptx"])
def test_ooxml_that_is_neither_zip_nor_ole_is_corrupt(name: str) -> None:
    assert reason_of(b"just some text", name) == "corrupt"


def test_a_truncated_zip_is_corrupt() -> None:
    assert reason_of(ooxml_bytes("docx")[:60], "a.docx") == "corrupt"


def test_a_pdf_that_does_not_parse_and_has_no_encrypt_is_corrupt() -> None:
    assert reason_of(b"%PDF-1.4\n" + bytes(range(256)) * 4, "a.pdf") == "corrupt"


def test_a_pdf_with_a_text_less_page_gives_an_empty_text() -> None:
    assert run(pdf_bytes(), "a.pdf").strip() == ""


def reader_that(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, script: str) -> Path:
    """Replace the reader process by a small script. Return a file that gets a line per start."""
    starts = tmp_path / "starts"
    code = f"import sys, time\nopen({str(starts)!r}, 'a').write('x\\n')\n{script}"
    monkeypatch.setattr(process, "_command", lambda: [sys.executable, "-c", code])
    monkeypatch.setattr(process, "_idle", [])
    return starts


READY = "print('{\"ready\": true}', flush=True)\nsys.stdin.readline()\n"


def test_a_slow_parse_is_a_timeout_and_its_process_is_stopped(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    starts = reader_that(monkeypatch, tmp_path, READY + "time.sleep(60)")
    begun = time.monotonic()
    assert reason_of(b"x", "a.html", timeout=0.2) == "timeout"
    assert time.monotonic() - begun < 20
    assert starts.read_text() == "x\n" and process._idle == []  # neither tried again nor kept


def test_a_parser_that_crashes_twice_is_corrupt(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    starts = reader_that(monkeypatch, tmp_path, READY + "sys.exit(9)")
    assert reason_of(b"x", "a.html") == "corrupt"
    assert starts.read_text() == "x\nx\n"


def test_a_reader_killed_while_it_waited_does_not_make_a_good_file_corrupt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(process, "_idle", [])
    assert run(b"<p>one</p>", "a.html") == "one"
    process._idle[0]._process.kill()
    assert run(b"<p>two</p>", "a.html") == "two"


def test_a_reader_is_kept_for_the_next_file_and_stopped_when_idle(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(process, "_idle", [])
    run(b"<p>one</p>", "a.html")
    (reader,) = process._idle
    monkeypatch.setattr(process, "IDLE_SECONDS", 0.05)
    run(b"<p>two</p>", "a.html")
    assert reader._process.wait(20) is not None and process._idle == []


@pytest.mark.parametrize(
    "script",
    ["sys.exit(1)", READY + 'print(\'{"broken": "no module"}\', flush=True)\ntime.sleep(9)'],
)
def test_a_broken_install_is_an_error_and_not_a_corrupt_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, script: str
) -> None:
    reader_that(monkeypatch, tmp_path, script)
    with pytest.raises(TctError) as caught:
        run(b"x", "a.html")
    assert caught.value.code == ErrorCode.internal
    for reader in process._idle:
        reader.stop()


# -- cache and markers -----------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _scans_read_no_text(monkeypatch: pytest.MonkeyPatch) -> None:
    """These tests read the texts themselves: the scan must not do it first."""
    monkeypatch.setattr(scan._Scan, "_index_text", lambda self: None)


@pytest.fixture
async def client(tct_home: Path) -> AsyncIterator[InProcessClient]:
    async with open_client(tct_home) as instance:
        yield instance


class Lock:
    """A context manager that counts how many times it was entered."""

    def __init__(self) -> None:
        self.entered = 0

    def __enter__(self) -> None:
        self.entered += 1

    def __exit__(self, *exc: object) -> None:
        return None


def cid(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def failed_reason(kb: KnowledgeBase, content_id: str) -> str | None:
    record = ContentRepository(kb.records, clock=kb.clock).get(content_id)
    assert record is not None
    return record.markers.failed.reason if record.markers.failed else None


async def scanned(client: InProcessClient, root: Path, **files: bytes) -> KnowledgeBase:
    for name, data in files.items():
        write(root / name.replace("__", "."), data)
    kb = await start(client, root)
    await scan_result(client, kb)
    return base_of(client, kb)


async def test_the_text_is_cached_by_hex_digest_and_read_back(
    client: InProcessClient, tmp_path: Path
) -> None:
    kb = await scanned(client, tmp_path / "base", a__txt=b"hello world")
    lock = Lock()
    assert content_text(kb, cid(b"hello world"), lock) == "hello world"
    digest = hashlib.sha256(b"hello world").hexdigest()
    cached = kb.local_dir / "cache" / "text" / digest[:2] / f"{digest}.txt"
    assert cached.read_text(encoding="utf-8") == "hello world"
    (tmp_path / "base" / "a.txt").unlink()  # the file is gone: the cache answers
    assert content_text(kb, cid(b"hello world"), lock) == "hello world"
    assert lock.entered == 0  # a success writes no record


async def test_an_empty_text_is_cached_and_is_not_a_failure(
    client: InProcessClient, tmp_path: Path
) -> None:
    kb = await scanned(client, tmp_path / "base", a__pdf=pdf_bytes())
    data = pdf_bytes()
    assert content_text(kb, cid(data), Lock()).strip() == ""  # type: ignore[union-attr]
    assert failed_reason(kb, cid(data)) is None


async def test_an_encrypted_file_sets_the_failed_marker_once_and_is_not_read_again(
    client: InProcessClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = (PROTECTED / "a1.docx").read_bytes()
    kb = await scanned(client, tmp_path / "base", a__docx=data)
    lock = Lock()
    assert content_text(kb, cid(data), lock) is None
    assert failed_reason(kb, cid(data)) == "encrypted" and lock.entered == 1
    monkeypatch.setattr(text_module, "extract", lambda *a, **k: pytest.fail("read again"))
    assert content_text(kb, cid(data), lock) is None


async def test_a_corrupt_file_sets_the_failed_marker(
    client: InProcessClient, tmp_path: Path
) -> None:
    data = ooxml_bytes("docx")[:60]
    kb = await scanned(client, tmp_path / "base", a__docx=data)
    assert content_text(kb, cid(data), Lock()) is None
    assert failed_reason(kb, cid(data)) == "corrupt"


async def test_a_timeout_does_not_set_the_failed_marker(
    client: InProcessClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    kb = await scanned(client, tmp_path / "base", a__txt=b"slow")

    def slow(stream: BinaryIO, name: str) -> str:
        raise ExtractionFailed("timeout")

    monkeypatch.setattr(text_module, "extract", slow)
    assert content_text(kb, cid(b"slow"), Lock()) is None
    assert failed_reason(kb, cid(b"slow")) is None


async def test_a_file_changed_since_the_scan_is_neither_cached_nor_marked(
    client: InProcessClient, tmp_path: Path
) -> None:
    root = tmp_path / "base"
    data = ooxml_bytes("docx")[:60]  # would be corrupt if it were read
    kb = await scanned(client, root, a__docx=data)
    (root / "a.docx").write_bytes(b"something else entirely")
    lock = Lock()
    assert content_text(kb, cid(data), lock) is None
    assert failed_reason(kb, cid(data)) is None and lock.entered == 0
    assert not (kb.local_dir / "cache").exists()


async def test_a_content_without_a_live_file_or_record_gives_none(
    client: InProcessClient, tmp_path: Path
) -> None:
    kb = await scanned(client, tmp_path / "base", a__txt=b"x")
    assert content_text(kb, cid(b"unknown"), Lock()) is None


async def test_a_bad_content_id_is_refused(client: InProcessClient, tmp_path: Path) -> None:
    from telcontar.core.errors import TctError

    kb = await scanned(client, tmp_path / "base", a__txt=b"x")
    with pytest.raises(TctError):
        content_text(kb, "../../etc/passwd", Lock())


async def test_retry_reruns_a_failed_content_and_a_success_clears_the_marker(
    client: InProcessClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    kb = await scanned(client, tmp_path / "base", a__txt=b"later")
    contents = ContentRepository(kb.records, clock=kb.clock)
    contents.set_failed(cid(b"later"), "unsupported")
    lock = Lock()
    assert content_text(kb, cid(b"later"), lock) is None  # without retry: not read
    assert content_text(kb, cid(b"later"), lock, retry=True) == "later"
    assert failed_reason(kb, cid(b"later")) is None and lock.entered == 1


# -- imports ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("module", ["telcontar.core.extraction.text", "telcontar.cli.main"])
def test_heavy_converters_are_not_imported_with_the_module(module: str) -> None:
    code = (
        f"import sys, {module}\n"
        "bad = [m for m in ('lxml', 'extract_msg', 'pypdfium2', 'openpyxl') if m in sys.modules]\n"
        "assert not bad, bad\n"
    )
    done = subprocess.run(
        [sys.executable, "-c", code], cwd=REPO, capture_output=True, text=True, timeout=120
    )
    assert done.returncode == 0, done.stderr
