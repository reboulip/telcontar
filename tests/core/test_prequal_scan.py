"""The L1 pre-qualification inside the scanner: what a scan records, that a rescan changes nothing,
moves, edits and copies, a crash at any point, files that cannot be read, and ``doc.list``'s level."""

from __future__ import annotations

import logging
import os
import threading
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from telcontar.core.client import InProcessClient
from telcontar.core.commands import scan as scan_command
from telcontar.core.documents import (
    ContentRecord,
    ContentRepository,
    DocumentRecord,
    DocumentRepository,
    merged_fields,
)
from telcontar.core.extraction import embedded
from telcontar.core.provenance import Basis, FieldSource, FieldValue
from telcontar.core.repository.base import KnowledgeBase
from telcontar.core.source import FileSystemSource
from telcontar.core.state import prequal
from telcontar.core.state.prequal import prequalify
from tests.support.prequal import eml_bytes, ooxml_bytes, pdf_bytes, write
from tests.support.scan import (
    Crash,
    CrashAt,
    FakeSource,
    base_of,
    by_path,
    install,
    iter_files,
    listing,
    normalized_projection,
    open_client,
    put,
    scan_ids,
    scan_result,
    start,
    table_count,
)

AT = "2026-12-05T09:00:00.000Z"  # the FakeClock of every engine these tests open
PRODUCER = "tct-prequal@1"
CONTRACT = "Reports/2026-03-14_contract-alpha_v2.docx"
DUPONT = "Contrat Dupont 2026/scan.pdf"
MAIL = "Mail/hello.eml"
PLAIN = "notes/plain.txt"
GENERIC = "IMG_1234.jpg"
DEFAULTS = "Reports/default props.docx"
ALL = [CONTRACT, DUPONT, MAIL, PLAIN, GENERIC, DEFAULTS]


@pytest.fixture(autouse=True)
def _a_crash_prints_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(threading, "excepthook", lambda args: None)


@pytest.fixture
async def client(tct_home: Path) -> AsyncIterator[InProcessClient]:
    async with open_client(tct_home) as instance:
        yield instance


@pytest.fixture
def base(tmp_path: Path) -> Path:
    return tmp_path / "base"


def build(root: Path) -> None:
    """Six files: a docx, a pdf and a mail with metadata, a text file, a generic name, and a docx
    whose properties are the tool defaults."""
    write(
        root / CONTRACT,
        ooxml_bytes(
            "docx",
            title="Contract Alpha",
            author="Ada Lovelace",
            created="2026-01-05T10:00:00Z",
            modified="2026-02-01T10:00:00Z",
        ),
    )
    write(
        root / DUPONT,
        pdf_bytes(
            {"Title": "Avenant", "Author": "Jean Dupont", "CreationDate": "D:20260110120000Z"}
        ),
    )
    write(
        root / MAIL,
        eml_bytes(
            subject="Hello", sender="Ada <ada@example.org>", date="Sat, 14 Mar 2026 09:30:00 +0000"
        ),
    )
    put(root, PLAIN, "just some text")
    write(root / GENERIC, b"\xff\xd8\xff\xe0 not really a picture")
    write(
        root / DEFAULTS,
        ooxml_bytes(
            "docx", title="Document1", author="User", created="2019-01-15T09:00:00Z", modified=None
        ),
    )


# -- looking at the records -----------------------------------------------------------------------


def records(handle: KnowledgeBase) -> tuple[DocumentRepository, ContentRepository]:
    return (
        DocumentRepository(handle.records, clock=handle.clock),
        ContentRepository(handle.records, clock=handle.clock),
    )


def doc_of(handle: KnowledgeBase, path: str) -> tuple[str, DocumentRecord]:
    rows = handle.state.query("SELECT doc_id FROM documents WHERE path = ?", (path,))
    assert len(rows) == 1, path
    docs, _contents = records(handle)
    doc = docs.get(rows[0]["doc_id"])
    assert doc is not None
    return rows[0]["doc_id"], doc


def both_of(handle: KnowledgeBase, path: str) -> tuple[DocumentRecord, ContentRecord]:
    _doc_id, doc = doc_of(handle, path)
    content = records(handle)[1].get(doc.content_id)
    assert content is not None
    return doc, content


def values(fields: dict[str, FieldValue]) -> dict[str, tuple[Any, str, float]]:
    return {name: (f.value, f.source.value, f.confidence) for name, f in fields.items()}


class Spy(FakeSource):
    """The real file system, recording opens, and able to fail the opens made *after* the hash
    phase (the scanner tells it when: see ``arming``)."""

    def __init__(
        self,
        root: Path,
        *,
        fail: dict[str, Callable[[], BaseException]] | None = None,
        fail_nth: tuple[int, Callable[[], BaseException]] | None = None,
    ) -> None:
        super().__init__(root)
        self.fail = fail or {}
        self.fail_nth = fail_nth
        self.armed = False
        self.after = 0
        self.after_hash: list[str] = []

    def open(self, rel: str) -> Any:
        if self.armed:
            self.after += 1
            if rel in self.fail:
                raise self.fail[rel]()
            if self.fail_nth is not None and self.after == self.fail_nth[0]:
                raise self.fail_nth[1]()
            self.after_hash.append(rel)
        return super().open(rel)


class Run:
    """Installs the real hook with a ``Spy`` source and runs scans through the engine."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, **spy: Any) -> None:
        self.monkeypatch = monkeypatch
        self.spy = spy
        self.sources: list[Spy] = []
        self.points: list[str] = []

    def factory(self, kb: KnowledgeBase) -> FileSystemSource:
        source = Spy(kb.root, **self.spy)
        self.sources.append(source)
        return source

    def hook(self, point: str) -> None:
        self.points.append(point)
        if point == "catch_up_done":  # the next thing the scanner does is the pre-qualification
            self.sources[-1].armed = True

    def install(self, **options: Any) -> None:
        install(
            self.monkeypatch,
            prequalify=prequalify,
            source=self.factory,
            hook=options.pop("hook", self.hook),
            **options,
        )

    async def scan(self, client: InProcessClient, kb: str, **options: Any) -> dict[str, Any]:
        self.install(**options)
        return await scan_result(client, kb)

    @property
    def reads(self) -> list[str]:
        """The files the last scan opened after it had hashed (the embedded reads)."""
        return self.sources[-1].after_hash


# -- the first scan -------------------------------------------------------------------------------


async def test_the_first_scan_records_the_deductions_with_their_provenance(
    client: InProcessClient, base: Path
) -> None:
    build(base)
    kb = await start(client, base)
    started = await client.call("kb.scan", {"kb": kb})  # the product wiring, no test double
    status = await client.job_wait(started["job_id"], 60)
    assert status["state"] == "succeeded", status["error"]
    result = status["result"]
    assert result["prequalified"] == 6 and result["embedded_reads"] == 6
    assert result["counts"]["new"] == 6 and result["errors"] == []
    handle = base_of(client, kb)

    doc, content = both_of(handle, CONTRACT)
    assert values(doc.fields) == {
        "title": ("contract alpha", "filename", 0.5),
        "date": ("2026-03-14", "filename", 0.6),
    }
    assert values(content.fields) == {
        "title": ("Contract Alpha", "embedded", 0.8),
        "author": ("Ada Lovelace", "embedded", 0.7),
        "date": ("2026-01-05", "embedded", 0.8),  # the date of creation, not of modification
    }
    assert content.embedded == {
        "title": "Contract Alpha",
        "author": "Ada Lovelace",
        "created": "2026-01-05T10:00:00Z",
        "modified": "2026-02-01T10:00:00Z",
        "last_modified_by": None,
    }
    field = doc.fields["title"]
    assert (field.producer, field.at, field.evidence) == (PRODUCER, AT, [])
    assert field.basis == Basis(content_id=doc.content_id)
    assert content.fields["author"].basis == Basis(content_id=doc.content_id)
    assert (doc.prequal.producer, doc.prequal.at) == (PRODUCER, AT)  # type: ignore[union-attr]
    assert (content.prequal.producer, content.prequal.at) == (PRODUCER, AT)  # type: ignore[union-attr]
    merged = merged_fields(doc, content)  # the embedded source is the stronger one
    assert merged["title"].value == "Contract Alpha" and merged["date"].value == "2026-01-05"

    doc, content = both_of(handle, DUPONT)
    assert values(doc.fields) == {
        "title": ("Contrat Dupont", "path", 0.4),
        "date": ("2026", "path", 0.5),
    }
    assert values(content.fields) == {
        "title": ("Avenant", "embedded", 0.8),
        "author": ("Jean Dupont", "embedded", 0.7),
        "date": ("2026-01-10", "embedded", 0.8),
    }

    doc, content = both_of(handle, MAIL)
    assert values(doc.fields) == {"title": ("hello", "filename", 0.5)}
    assert values(content.fields) == {
        "title": ("Hello", "embedded", 0.8),
        "author": ("Ada", "embedded", 0.7),
        "date": ("2026-03-14", "embedded", 0.8),
    }

    doc, content = both_of(handle, PLAIN)  # nothing to read, but it was looked at: stamped
    assert values(doc.fields) == {"title": ("plain", "filename", 0.5)}
    assert content.fields == {} and content.embedded is None
    assert content.prequal is not None and doc.prequal is not None

    doc, content = both_of(handle, GENERIC)  # a generic name says nothing
    assert doc.fields == {} and content.fields == {}
    assert content.prequal is not None and doc.prequal is not None

    doc, content = both_of(handle, DEFAULTS)  # tool defaults: kept raw, deduce nothing
    assert content.embedded is not None
    assert (content.embedded["title"], content.embedded["author"]) == ("Document1", "User")
    assert values(content.fields) == {"date": ("2019-01-15", "embedded", 0.8)}
    assert values(doc.fields) == {"title": ("default props", "filename", 0.5)}


async def test_every_document_is_level_one_after_the_first_scan(
    client: InProcessClient, base: Path
) -> None:
    build(base)
    kb = await start(client, base)
    started = await client.call("kb.scan", {"kb": kb})
    await client.job_wait(started["job_id"], 60)
    items = await listing(client, kb)
    assert {item["level"] for item in items} == {"L1"}
    assert len(await listing(client, kb, level="L1")) == 6
    assert await listing(client, kb, level="L0") == []


async def test_a_prequalifying_scan_changes_no_file_axis_state(
    tct_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The same tree, scanned with and without the pre-qualification, then changed and scanned
    again: counts, states, ``from`` and ``duplicate`` are identical."""

    async def states(root: Path, *, qualify: bool) -> list[Any]:
        build(root)
        out: list[Any] = []
        async with open_client(tct_home) as client:
            kb = await start(client, root)
            run = Run(monkeypatch)
            for step in range(2):
                if qualify:
                    result = await run.scan(client, kb)
                else:
                    install(monkeypatch)
                    result = await scan_result(client, kb)
                items = await listing(client, kb)
                out.append(
                    (
                        result["counts"],
                        sorted((i["path"], i["state"], i["from"], i["duplicate"]) for i in items),
                    )
                )
                if step == 0:
                    os.rename(root / PLAIN, root / "notes/renamed-plain.txt")
                    write(root / CONTRACT, ooxml_bytes("docx", title="Revised"))
                    put(root, "notes/copy-of-plain.txt", "just some text")
        return out

    assert await states(tmp_path / "with", qualify=True) == await states(
        tmp_path / "without", qualify=False
    )


# -- the second scan ------------------------------------------------------------------------------


async def test_an_unchanged_rescan_writes_no_record_line_and_reads_no_file(
    client: InProcessClient, base: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    build(base)
    kb = await start(client, base)
    run = Run(monkeypatch)
    first = await run.scan(client, kb)
    assert first["prequalified"] == 6 and first["embedded_reads"] == 6
    assert sorted(run.reads) == sorted(ALL)  # one embedded read per file
    handle = base_of(client, kb)
    stamps = handle.records.shard_stamps()
    second = await run.scan(client, kb)
    assert handle.records.shard_stamps() == stamps  # zero lines written
    assert second["prequalified"] == 0 and second["embedded_reads"] == 0
    assert second["hashed_files"] == 0 and run.sources[-1].opened == []  # not one file opened
    assert second["counts"]["unchanged"] == 6
    assert {item["level"] for item in await listing(client, kb)} == {"L1"}
    third = await run.scan(client, kb)  # and again: nothing accumulates
    assert handle.records.shard_stamps() == stamps and third["prequalified"] == 0


async def test_a_moved_file_gets_the_deductions_of_its_new_name_and_is_not_read_again(
    client: InProcessClient, base: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    build(base)
    kb = await start(client, base)
    run = Run(monkeypatch)
    await run.scan(client, kb)
    handle = base_of(client, kb)
    before, content_before = both_of(handle, PLAIN)
    new_path = "Archive/2025-11-02 Minutes of the board v3.txt"
    (base / "Archive").mkdir()
    os.rename(base / PLAIN, base / new_path)
    second = await run.scan(client, kb)
    assert second["prequalified"] == 1 and second["embedded_reads"] == 0 and run.reads == []
    after, content_after = both_of(handle, new_path)
    assert values(after.fields) == {
        "title": ("Minutes of the board", "filename", 0.5),
        "date": ("2025-11-02", "filename", 0.6),
    }
    assert after.content_id == before.content_id and content_after == content_before
    assert after.prequal == before.prequal  # the stamp is not renewed
    # prequalification touches neither the lineage nor the file state
    assert (after.last_change.kind, after.last_change.from_) == ("moved", PLAIN)
    assert after.first_seen == before.first_seen and after.missing is None
    state = {item["path"]: item for item in await listing(client, kb)}[new_path]
    assert (state["state"], state["from"], state["level"]) == ("moved", PLAIN, "L1")


async def test_a_modified_file_is_read_again_and_its_new_content_is_stamped(
    client: InProcessClient, base: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    build(base)
    kb = await start(client, base)
    run = Run(monkeypatch)
    await run.scan(client, kb)
    handle = base_of(client, kb)
    before, old_content = both_of(handle, CONTRACT)
    write(
        base / CONTRACT,
        ooxml_bytes("docx", title="Contract Beta", author="Bob", created="2026-06-01T08:00:00Z"),
        mtime=1_500_000_100,
    )
    second = await run.scan(client, kb)
    assert second["prequalified"] == 1 and second["embedded_reads"] == 1 and run.reads == [CONTRACT]
    after, new_content = both_of(handle, CONTRACT)
    assert after.content_id != before.content_id
    assert (
        after.last_change.kind == "modified" and after.versions[0].content_id == before.content_id
    )
    assert values(new_content.fields) == {
        "title": ("Contract Beta", "embedded", 0.8),
        "author": ("Bob", "embedded", 0.7),
        "date": ("2026-06-01", "embedded", 0.8),
    }
    assert new_content.prequal is not None
    assert after.fields["title"].basis.content_id == after.content_id  # derived for this content
    assert after.fields["title"].value == "contract alpha"  # the name did not change
    assert records(handle)[1].get(before.content_id) == old_content  # the old one is left alone
    assert next(i for i in await listing(client, kb) if i["path"] == CONTRACT)["level"] == "L1"


async def test_a_copy_shares_the_embedded_facts_and_keeps_its_own_name_deductions(
    client: InProcessClient, base: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    build(base)
    kb = await start(client, base)
    run = Run(monkeypatch)
    await run.scan(client, kb)
    handle = base_of(client, kb)
    copy_path = "Reports/Copie de Quarterly figures 2026-04-01.docx"
    write(base / copy_path, (base / CONTRACT).read_bytes())
    second = await run.scan(client, kb)
    assert second["prequalified"] == 1 and second["embedded_reads"] == 0 and run.reads == []
    original, original_content = both_of(handle, CONTRACT)
    copy, copy_content = both_of(handle, copy_path)
    assert copy.content_id == original.content_id and copy_content == original_content
    assert values(copy.fields) == {
        "title": ("Quarterly figures", "filename", 0.5),
        "date": ("2026-04-01", "filename", 0.6),
    }
    assert values(original.fields)["title"][0] == "contract alpha"  # each keeps its own
    items = by_path(await listing(client, kb))
    assert items[copy_path]["duplicate"] and items[CONTRACT]["duplicate"]
    assert items[copy_path]["level"] == items[CONTRACT]["level"] == "L1"


async def test_identical_files_are_read_once_at_the_first_scan(
    client: InProcessClient, base: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("one.docx", "two.docx", "three.docx"):
        write(base / "docs" / name, ooxml_bytes("docx", title="Same", author="Ada"))
    kb = await start(client, base)
    run = Run(monkeypatch)
    result = await run.scan(client, kb)
    assert result["prequalified"] == 3 and result["embedded_reads"] == 1 and len(run.reads) == 1
    assert {item["level"] for item in await listing(client, kb)} == {"L1"}


async def test_a_human_value_survives_and_the_embedded_deduction_becomes_a_proposal(
    client: InProcessClient, base: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A person edits a title (it lives on the content record, shared by every copy) before the
    pre-qualification reads the file: the embedded title is kept as a proposal."""
    build(base)
    kb = await start(client, base)
    run = Run(monkeypatch, fail={CONTRACT: lambda: PermissionError(13, "locked")})
    await run.scan(client, kb)  # the file could not be read: its content is not stamped yet
    handle = base_of(client, kb)
    doc, content = both_of(handle, CONTRACT)
    assert content.prequal is None
    contents = records(handle)[1]
    human = FieldValue(
        value="Board contract",
        source=FieldSource.human,
        confidence=1.0,
        basis=Basis(content_id=doc.content_id),
        producer="user",
        at=AT,
    )
    assert contents.set_field(doc.content_id, "title", human)
    handle.state.catch_up()
    await Run(monkeypatch).scan(client, kb)
    _doc, content = both_of(handle, CONTRACT)
    assert content.fields["title"].value == "Board contract"
    assert content.fields["title"].source is FieldSource.human
    assert [p.value for p in content.proposals["title"]] == ["Contract Alpha"]
    assert content.fields["author"].value == "Ada Lovelace"  # the other fields are filled as usual
    assert content.prequal is not None


# -- documents that are not live, and documents scanned before the hook -----------------------------


async def test_documents_scanned_before_the_hook_existed_are_prequalified_by_the_next_scan(
    client: InProcessClient, base: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    build(base)
    kb = await start(client, base)
    install(monkeypatch)  # a scanner that stops before the L1 phase
    await scan_result(client, kb)
    assert {item["level"] for item in await listing(client, kb)} == {"L0"}
    run = Run(monkeypatch)
    second = await run.scan(client, kb)
    assert second["counts"]["unchanged"] == 6  # nothing changed on disk...
    assert second["prequalified"] == 6 and second["embedded_reads"] == 6  # ...yet all were sorted
    assert {item["level"] for item in await listing(client, kb)} == {"L1"}


async def test_missing_and_ignored_documents_are_left_alone(
    client: InProcessClient, base: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    build(base)
    kb = await start(client, base)
    install(monkeypatch)
    await scan_result(client, kb)
    (base / PLAIN).unlink()
    (base / ".tctignore").write_text("Reports/\n", encoding="utf-8")
    run = Run(monkeypatch)
    result = await run.scan(client, kb)
    assert result["counts"]["missing"] == 1 and result["counts"]["ignored"] == 2
    assert result["prequalified"] == 3 and result["embedded_reads"] == 3
    assert sorted(run.reads) == sorted([DUPONT, MAIL, GENERIC])
    handle = base_of(client, kb)
    for untouched in (PLAIN, CONTRACT, DEFAULTS):
        doc, content = both_of(handle, untouched)
        assert doc.prequal is None and doc.fields == {} and content.prequal is None
    items = by_path(await listing(client, kb))
    assert items[PLAIN]["level"] == items[CONTRACT]["level"] == "L0"
    assert items[DUPONT]["level"] == "L1"


# -- files that cannot be read ---------------------------------------------------------------------


async def test_unreadable_formats_and_hostile_files_are_stamped_without_facts(
    client: InProcessClient, base: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    good = ooxml_bytes("docx", title="Fine", author="Ada")
    write(base / "truncated.docx", good[: len(good) // 2])
    write(base / "garbage.pdf", b"%PDF-1.7\n" + bytes(range(256)) * 20)
    write(base / "not-a-mail.eml", b"just text, no headers at all\n")
    write(base / "bomb.docx", ooxml_bytes("docx", core=b"<!DOCTYPE x [<!ENTITY a 'aa'>]><x/>"))
    encrypted = pdf_bytes(
        {"Title": "Secret"},
        extra_trailer=(
            b"/Encrypt << /Filter /Standard /V 1 /R 2 /P -4 /O (aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa) "
            b"/U (bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb) >> /ID [(abcdefghijklmnop) (abcdefghijklmnop)]"
        ),
    )
    write(base / "encrypted.pdf", encrypted)
    write(base / "empty.bin", b"")
    kb = await start(client, base)
    run = Run(monkeypatch)
    result = await run.scan(client, kb)
    assert result["errors"] == []  # an unreadable *format* is not an error of the scan
    assert result["prequalified"] == 6 and result["embedded_reads"] == 6
    handle = base_of(client, kb)
    for name in ("truncated.docx", "garbage.pdf", "not-a-mail.eml", "bomb.docx", "encrypted.pdf"):
        doc, content = both_of(handle, name)
        assert content.embedded is None and content.fields == {}, name
        assert content.prequal is not None and doc.prequal is not None, name
    assert {item["level"] for item in await listing(client, kb)} == {"L1"}
    stamps = handle.records.shard_stamps()
    again = await run.scan(client, kb)
    assert again["embedded_reads"] == 0 and run.reads == []  # stamped: not opened again
    assert handle.records.shard_stamps() == stamps


async def test_a_pdf_over_the_size_cap_is_stamped_without_being_parsed(
    client: InProcessClient, base: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = pdf_bytes({"Title": "Big one"})
    write(base / "big.pdf", data)
    monkeypatch.setattr(embedded, "MAX_PDF_BYTES", len(data) - 1)
    kb = await start(client, base)
    run = Run(monkeypatch)
    await run.scan(client, kb)
    doc, content = both_of(base_of(client, kb), "big.pdf")
    assert content.embedded is None and content.prequal is not None and doc.prequal is not None


async def test_a_file_that_cannot_be_opened_stays_unstamped_and_is_tried_again(
    client: InProcessClient,
    base: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    build(base)
    kb = await start(client, base)
    run = Run(
        monkeypatch, fail={CONTRACT: lambda: PermissionError(13, "Permission denied (sharing)")}
    )
    with caplog.at_level(logging.WARNING, logger="telcontar.core.state.prequal"):
        first = await run.scan(client, kb)
    assert first["counts"]["new"] == 6 and first["errors"] == []  # the scan did not fail
    assert first["embedded_reads"] == 5  # the file that failed was not read
    handle = base_of(client, kb)
    doc, content = both_of(handle, CONTRACT)
    assert doc.prequal is not None  # the name deductions do not need the file
    assert doc.fields["title"].value == "contract alpha"
    assert content.prequal is None and content.fields == {} and content.embedded is None
    levels = {item["path"]: item["level"] for item in await listing(client, kb)}
    assert levels[CONTRACT] == "L0"
    assert sorted(p for p, v in levels.items() if v == "L1") == sorted(
        p for p in ALL if p != CONTRACT
    )
    assert len(await listing(client, kb, level="L0")) == 1
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    text = warnings[0].getMessage()
    assert doc.content_id in text and "Permission denied" in text and "PermissionError" in text
    assert "Reports" not in text and ".docx" not in text  # no file name, no content
    # the next scan, with a source that works, finishes the job and nothing else
    healed = Run(monkeypatch)
    second = await healed.scan(client, kb)
    assert healed.reads == [CONTRACT] and second["embedded_reads"] == 1
    assert second["prequalified"] == 0  # the document was stamped already
    assert both_of(handle, CONTRACT)[1].prequal is not None
    assert {item["level"] for item in await listing(client, kb)} == {"L1"}


async def test_another_copy_is_tried_when_the_first_cannot_be_opened(
    client: InProcessClient, base: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = ooxml_bytes("docx", title="Twin", author="Ada")
    write(base / "a/first.docx", data)
    write(base / "b/second.docx", data)
    kb = await start(client, base)
    run = Run(monkeypatch, fail={"a/first.docx": lambda: PermissionError(13, "locked")})
    result = await run.scan(client, kb)
    assert result["embedded_reads"] == 1 and run.reads == ["b/second.docx"]
    assert {item["level"] for item in await listing(client, kb)} == {"L1"}


async def test_a_file_that_changed_since_it_was_hashed_is_not_read_for_the_old_content(
    client: InProcessClient,
    base: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    write(base / "alpha.docx", ooxml_bytes("docx", title="Before", author="Ada"))
    kb = await start(client, base)
    run = Run(monkeypatch)

    def swap(point: str) -> None:  # the file changes between the hash and the embedded read
        run.hook(point)
        if point == "catch_up_done":
            write(
                base / "alpha.docx",
                ooxml_bytes("docx", title="After, longer", author="Ada Lovelace"),
            )

    with caplog.at_level(logging.WARNING, logger="telcontar.core.state.prequal"):
        result = await run.scan(client, kb, hook=swap)
    assert result["embedded_reads"] == 1
    assert "changed since it was hashed" in caplog.text
    doc, content = both_of(base_of(client, kb), "alpha.docx")
    assert content.prequal is None and content.embedded is None  # not the facts of the new bytes
    again = await run.scan(client, kb)  # the next scan sees the new bytes and sorts it out
    assert again["counts"]["modified"] == 1 and again["prequalified"] == 1
    doc, content = both_of(base_of(client, kb), "alpha.docx")
    assert content.prequal is not None and values(content.fields)["title"][0] == "After, longer"


# -- a crash at any point ---------------------------------------------------------------------------

BATCHES = {"fingerprint_batch": 4, "commit_batch": 2}


async def final_state(client: InProcessClient, kb: str) -> dict[str, Any]:
    handle = base_of(client, kb)
    docs, contents = records(handle)
    return {
        "projection": normalized_projection(handle),
        "fields": sorted(
            (doc.path, name, f.value, f.source.value, f.confidence)
            for _id, doc in docs.all()
            for name, f in doc.fields.items()
        )
        + sorted(
            (cid, name, f.value, f.source.value, f.confidence)
            for cid, content in contents.all()
            for name, f in content.fields.items()
        ),
        "items": sorted(
            (i["path"], i["state"], i["level"], i["duplicate"]) for i in await listing(client, kb)
        ),
        "scans": len(scan_ids(handle)),
        "work": table_count(handle, "scan_work"),
        "lines": sum(
            len(p.read_bytes().splitlines()) for p in handle.layout.records.rglob("*.jsonl")
        ),
    }


async def crash_and_resume(
    client: InProcessClient,
    tct_home: Path,
    base: Path,
    kb: str,
    monkeypatch: pytest.MonkeyPatch,
    **crash: Any,
) -> dict[str, Any]:
    """Scan with ``crash`` installed, kill the engine, restart it and resume the same job."""
    run = Run(monkeypatch, **crash.pop("spy", {}))
    run.install(**BATCHES, **crash)
    killed = (await client.call("kb.scan", {"kb": kb}))["job_id"]
    assert client.engine.jobs.join(killed, timeout=30)
    assert client.engine.jobs.status(killed)["state"] == "running"  # a crash records nothing
    await client.aclose()
    async with open_client(tct_home) as restarted:
        await restarted.open_kb(base)
        assert (await restarted.job_status(killed))["state"] == "interrupted"
        Run(monkeypatch).install(**BATCHES)
        resumed = await restarted.call("kb.scan", {"kb": kb})
        assert resumed["job_id"] == killed
        status = await restarted.job_wait(killed, 60)
        assert status["state"] == "succeeded", status["error"]
        status["_final"] = await final_state(restarted, kb)
        return status


async def clean_state(
    tct_home: Path, base: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[dict[str, Any], dict[str, Any]]:
    build(base)
    async with open_client(tct_home) as client:
        kb = await start(client, base)
        result = await Run(monkeypatch).scan(client, kb, **BATCHES)
        return result, await final_state(client, kb)


def fail_on_call(number: int, original: Callable[..., Any]) -> Callable[..., Any]:
    """A replacement for a ``_Sweep`` method that raises ``Crash`` on its ``number``-th call."""
    calls = {"n": 0}

    def wrapper(*args: Any, **kwargs: Any) -> Any:
        calls["n"] += 1
        if calls["n"] == number:
            raise Crash(f"call {number}")
        return original(*args, **kwargs)

    return wrapper


@pytest.mark.parametrize(
    "where", ["prequal_done", "document_chunk", "content_read", "content_chunk"]
)
async def test_a_crash_in_the_prequalification_resumes_to_the_same_state(
    tct_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, where: str
) -> None:
    clean_result, clean = await clean_state(tct_home, tmp_path / "clean", monkeypatch)
    monkeypatch.setattr(prequal, "CHUNK", 2)  # several chunks, so a crash can fall between two
    monkeypatch.setattr(prequal, "CONTENT_CHUNK", 2)
    options: dict[str, Any] = {}
    if where == "prequal_done":
        options["hook"] = CrashAt("prequal_done")
    elif where == "document_chunk":
        original = prequal._Sweep._qualify_document
        monkeypatch.setattr(prequal._Sweep, "_qualify_document", fail_on_call(3, original))
    elif where == "content_read":
        options["spy"] = {"fail_nth": (3, lambda: Crash("while reading"))}
    else:
        original_content = prequal._Sweep._qualify_content
        monkeypatch.setattr(prequal._Sweep, "_qualify_content", fail_on_call(3, original_content))
    base = tmp_path / "crashed"
    build(base)
    async with open_client(tct_home) as client:
        kb = await start(client, base)
        status = await crash_and_resume(client, tct_home, base, kb, monkeypatch, **options)
    state = status["_final"]
    assert state["fields"] == clean["fields"]
    assert state["items"] == clean["items"] and {i[2] for i in state["items"]} == {"L1"}
    assert state["projection"] == clean["projection"]
    assert state["scans"] == clean["scans"] == 1 and state["work"] == 0
    assert state["lines"] == clean["lines"]  # a replay re-writes nothing it had written
    stable = {k: v for k, v in status["result"].items() if k not in ("scan_id", "duration_ms")}
    unchanged = {k: v for k, v in clean_result.items() if k not in ("scan_id", "duration_ms")}
    for key in ("prequalified", "embedded_reads"):  # counts say what *this* call did
        assert stable.pop(key) <= unchanged.pop(key)
    assert stable == unchanged


async def test_a_resume_after_the_sweep_finished_writes_nothing_and_reads_nothing(
    tct_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = tmp_path / "base"
    build(base)
    async with open_client(tct_home) as client:
        kb = await start(client, base)
        status = await crash_and_resume(
            client, tct_home, base, kb, monkeypatch, hook=CrashAt("prequal_done")
        )
    assert status["result"]["prequalified"] == 0 and status["result"]["embedded_reads"] == 0
    assert status["_final"]["items"] and {i[2] for i in status["_final"]["items"]} == {"L1"}


# -- the wiring and the leak rule ----------------------------------------------------------------------


def test_the_scan_command_builds_its_handler_with_the_hook(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}

    def spy(lookup: Any, cloud: Any, *args: Any, **kwargs: Any) -> Any:
        captured.update(kwargs)
        return lambda ctx: None

    monkeypatch.setattr(scan_command, "scan_handler", spy)
    scan_command._default_handler(SimpleNamespace(resolve_kb=None))  # type: ignore[arg-type]
    assert captured["prequalify"] is prequalify


async def test_a_scan_leaves_the_tree_alone_and_writes_nothing_in_the_real_home(
    client: InProcessClient, base: Path
) -> None:
    build(base)
    kb = await start(client, base)
    started = await client.call("kb.scan", {"kb": kb})
    await client.job_wait(started["job_id"], 60)
    inside = {p.relative_to(base).as_posix() for p in iter_files(base)}
    assert inside == set(ALL)  # the tree itself is untouched; everything else is under .tct
    assert not (Path.home() / ".telcontar").exists()
