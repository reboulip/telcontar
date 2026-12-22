"""Document and content records: schemas, lineage operations, lookups and no-op writes."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from telcontar.core.documents import (
    Change,
    ContentRecord,
    DocumentRecord,
    Failure,
    Prequal,
    dump_record,
    merged_fields,
)
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.ids import is_ulid
from telcontar.core.provenance import FieldSource, FieldValue
from tests.support.documents import SCAN_1, SCAN_2, SCAN_3, Repos, content_id, field, make_repos

A = content_id("a")
B = content_id("b")
C = content_id("c")


@pytest.fixture
def repos(tmp_path: Path) -> Repos:
    return make_repos(tmp_path / "base")


def code_of(error: pytest.ExceptionInfo[TctError]) -> str:
    return str(error.value.code)


def doc_data(repos: Repos, doc_id: str) -> dict[str, Any]:
    data = repos.store.get("doc", doc_id)
    assert data is not None
    return data


# -- schemas ---------------------------------------------------------------------------------------


def test_create_writes_the_documented_shape(repos: Repos) -> None:
    doc_id = repos.docs.create("notes/a.txt", A, scan=SCAN_1)
    assert is_ulid(doc_id)
    assert doc_data(repos, doc_id) == {
        "path": "notes/a.txt",
        "content_id": A,
        "first_seen": {"at": "2026-12-05T09:00:00.000Z", "scan": SCAN_1},
        "last_change": {
            "kind": "new",
            "at": "2026-12-05T09:00:00.000Z",
            "scan": SCAN_1,
            "from": None,
        },
        "missing": None,
        "versions": [],
        "locations": [{"path": "notes/a.txt", "until": None, "scan": None}],
        "fields": {},
        "proposals": {},
        "markers": {"excluded": False, "quarantined": False, "trashed": False},
        "prequal": None,
    }


def test_a_content_record_has_the_documented_shape(repos: Repos) -> None:
    repos.contents.ensure(A, size=12)
    assert repos.store.get("content", A) == {
        "size": 12,
        "fields": {},
        "proposals": {},
        "markers": {"failed": None},
        "embedded": None,
        "prequal": None,
    }


def test_the_from_key_is_written_as_from_and_read_back() -> None:
    change = Change(kind="moved", at="2026-12-05T09:00:00.000Z", scan=SCAN_1, from_="old/a.txt")
    dumped = dump_record(change)
    assert dumped["from"] == "old/a.txt" and "from_" not in dumped
    assert Change.model_validate(dumped).from_ == "old/a.txt"
    by_name = {key: value for key, value in dumped.items() if key != "from"}
    assert Change.model_validate({**by_name, "from_": "by-name"}).from_ == "by-name"
    assert Change(kind="new", at="x", scan="y").from_ is None


def test_a_stored_record_keeps_keys_this_version_does_not_know(repos: Repos) -> None:
    doc_id = repos.docs.create("a.txt", A, scan=SCAN_1)
    data = doc_data(repos, doc_id)
    data["future_top"] = {"k": [1, 2]}
    data["first_seen"]["future_stamp"] = 1
    data["locations"][0]["future_location"] = True
    data["markers"]["future_marker"] = 7
    repos.store.upsert("doc", doc_id, data)
    repos.docs.set_field(doc_id, "title", field("T", "filename", content=A))
    repos.docs.mark_missing(doc_id, scan=SCAN_2)
    repos.docs.record_move(doc_id, "b.txt", scan=SCAN_3)
    stored = doc_data(repos, doc_id)
    assert stored["future_top"] == {"k": [1, 2]}
    assert stored["first_seen"]["future_stamp"] == 1
    assert stored["last_change"]["kind"] == "moved"  # a new event replaces the old one whole
    assert stored["locations"][0]["future_location"] is True
    assert stored["markers"]["future_marker"] == 7
    assert stored["fields"]["title"]["source"] == "filename"


def test_unknown_keys_inside_fields_evidence_and_basis_survive_a_content_write(
    repos: Repos,
) -> None:
    repos.contents.ensure(A, size=1)
    wire = field("T", "fulltext", content=A).model_dump(mode="json", by_alias=True)
    wire["future_f"] = 1
    wire["evidence"] = [{"fragment": f"{A}#page=1", "quote": "q", "future_e": 2}]
    wire["basis"]["future_b"] = 3
    data = repos.store.get("content", A)
    assert data is not None
    data["fields"] = {"title": wire}
    data["future_top"] = "kept"
    repos.store.upsert("content", A, data)
    repos.contents.set_failed(A, "encrypted")
    stored = repos.store.get("content", A)
    assert stored is not None
    assert stored["fields"]["title"] == wire
    assert stored["future_top"] == "kept"


def test_a_record_that_does_not_fit_its_schema_raises_kb_invalid(repos: Repos) -> None:
    doc_id = repos.docs.create("a.txt", A, scan=SCAN_1)
    data = doc_data(repos, doc_id)
    data["content_id"] = "not-a-hash"
    del data["first_seen"]
    repos.store.upsert("doc", doc_id, data)
    with pytest.raises(TctError) as caught:
        repos.docs.get(doc_id)
    assert code_of(caught) == ErrorCode.kb_invalid
    assert caught.value.data is not None and caught.value.data["id"] == doc_id
    wheres = {problem["where"] for problem in caught.value.data["errors"]}
    assert {"content_id", "first_seen"} <= wheres
    with pytest.raises(TctError):
        list(repos.docs.all())
    assert "not-a-hash" not in caught.value.message  # contents never go into messages


def test_models_reject_bad_values() -> None:
    with pytest.raises(ValidationError):
        ContentRecord(size=-1)
    with pytest.raises(ValidationError):
        Change(kind="renamed", at="x", scan="y")  # type: ignore[arg-type]
    assert Failure(reason="r", at="x").reason == "r"


# -- lineage ---------------------------------------------------------------------------------------


def test_a_move_closes_the_old_location_and_keeps_the_lineage(repos: Repos) -> None:
    doc_id = repos.docs.create("old/a.txt", A, scan=SCAN_1)
    repos.clock.advance(minutes=5)
    assert repos.docs.record_move(doc_id, "new/a.txt", scan=SCAN_2) is True
    doc = repos.docs.get(doc_id)
    assert doc is not None
    assert doc.path == "new/a.txt" and doc.content_id == A
    assert doc.last_change.kind == "moved"
    assert doc.last_change.from_ == "old/a.txt"
    assert doc.last_change.scan == SCAN_2
    assert [(loc.path, loc.until, loc.scan) for loc in doc.locations] == [
        ("old/a.txt", "2026-12-05T09:05:00.000Z", SCAN_2),
        ("new/a.txt", None, None),
    ]
    assert doc.first_seen.scan == SCAN_1 and doc.first_seen.at == "2026-12-05T09:00:00.000Z"
    assert doc_data(repos, doc_id)["last_change"]["from"] == "old/a.txt"


def test_a_modification_keeps_the_doc_id_and_pushes_the_old_content_to_versions(
    repos: Repos,
) -> None:
    doc_id = repos.docs.create("a.txt", A, scan=SCAN_1)
    repos.clock.advance(hours=1)
    assert repos.docs.record_modification(doc_id, B, scan=SCAN_2) is True
    repos.clock.advance(hours=1)
    assert repos.docs.record_modification(doc_id, C, scan=SCAN_3) is True
    doc = repos.docs.get(doc_id)
    assert doc is not None
    assert doc.content_id == C and doc.path == "a.txt"
    assert doc.last_change.kind == "modified" and doc.last_change.from_ is None
    assert [(v.content_id, v.until, v.scan) for v in doc.versions] == [
        (A, "2026-12-05T10:00:00.000Z", SCAN_2),
        (B, "2026-12-05T11:00:00.000Z", SCAN_3),
    ]
    assert doc.first_seen.scan == SCAN_1
    assert [loc.path for loc in doc.locations] == ["a.txt"]


def test_missing_is_sticky_and_present_clears_it(repos: Repos) -> None:
    doc_id = repos.docs.create("a.txt", A, scan=SCAN_1)
    repos.clock.advance(minutes=1)
    assert repos.docs.mark_missing(doc_id, scan=SCAN_2) is True
    repos.clock.advance(minutes=1)
    assert repos.docs.mark_missing(doc_id, scan=SCAN_3) is False  # keeps the first "since"
    doc = repos.docs.get(doc_id)
    assert doc is not None and doc.missing is not None
    assert (doc.missing.at, doc.missing.scan) == ("2026-12-05T09:01:00.000Z", SCAN_2)
    assert doc.last_change.kind == "new"  # untouched
    assert repos.docs.mark_present(doc_id, scan=SCAN_3) is True
    doc = repos.docs.get(doc_id)
    assert doc is not None and doc.missing is None and doc.last_change.kind == "new"
    assert repos.docs.mark_present(doc_id, scan=SCAN_3) is False


def test_a_missing_document_that_comes_back_moved_or_modified_is_present_again(
    repos: Repos,
) -> None:
    moved = repos.docs.create("a.txt", A, scan=SCAN_1)
    edited = repos.docs.create("b.txt", B, scan=SCAN_1)
    repos.docs.mark_missing(moved, scan=SCAN_2)
    repos.docs.mark_missing(edited, scan=SCAN_2)
    repos.docs.record_move(moved, "elsewhere/a.txt", scan=SCAN_3)
    repos.docs.record_modification(edited, C, scan=SCAN_3)
    for doc_id in (moved, edited):
        doc = repos.docs.get(doc_id)
        assert doc is not None and doc.missing is None


def test_the_first_seen_stamp_never_changes(repos: Repos) -> None:
    doc_id = repos.docs.create("a.txt", A, scan=SCAN_1)
    first = doc_data(repos, doc_id)["first_seen"]
    repos.clock.advance(days=3)
    repos.docs.record_move(doc_id, "b.txt", scan=SCAN_2)
    repos.docs.record_modification(doc_id, B, scan=SCAN_2)
    repos.docs.mark_missing(doc_id, scan=SCAN_3)
    repos.docs.mark_present(doc_id, scan=SCAN_3)
    assert doc_data(repos, doc_id)["first_seen"] == first


def test_the_path_is_always_the_open_location(repos: Repos) -> None:
    doc_id = repos.docs.create("a.txt", A, scan=SCAN_1)
    for step, path in enumerate(["b.txt", "c/d.txt", "a.txt", "a.txt", "e.txt"]):
        repos.clock.advance(seconds=1)
        repos.docs.record_move(doc_id, path, scan=f"scan-{step}")
        doc = repos.docs.get(doc_id)
        assert doc is not None
        open_ones = [loc for loc in doc.locations if loc.until is None]
        assert [loc.path for loc in open_ones] == [doc.path]
        assert all(loc.scan is not None for loc in doc.locations if loc.until is not None)


def test_unknown_documents_and_bad_arguments_are_invalid_arguments(repos: Repos) -> None:
    ghost = "01JGHOST00000000000000000A"
    doc_id = repos.docs.create("a.txt", A, scan=SCAN_1)
    calls: list[Any] = [
        lambda: repos.docs.record_move(ghost, "b.txt", scan=SCAN_2),
        lambda: repos.docs.mark_missing(ghost, scan=SCAN_2),
        lambda: repos.docs.create("", A, scan=SCAN_2),
        lambda: repos.docs.create("/abs/a.txt", A, scan=SCAN_2),
        lambda: repos.docs.create("x/../a.txt", A, scan=SCAN_2),
        lambda: repos.docs.create("a.txt", "abc", scan=SCAN_2),
        lambda: repos.docs.create("a.txt", A, scan=""),
        lambda: repos.docs.record_move(doc_id, "", scan=SCAN_2),
        lambda: repos.docs.record_modification(doc_id, "nope", scan=SCAN_2),
        lambda: repos.docs.set_marker(doc_id, "failed", True),
        lambda: repos.docs.set_field(doc_id, "", field("x", "filename")),
        lambda: repos.contents.ensure(A, size=-1),
        lambda: repos.contents.ensure("abc", size=1),
        lambda: repos.contents.set_failed(A, ""),
        lambda: repos.contents.set_failed(B, "unreadable"),  # no such content
    ]
    for call in calls:
        with pytest.raises(TctError) as caught:
            call()
        assert code_of(caught) == ErrorCode.invalid_argument


# -- no-op writes ----------------------------------------------------------------------------------


def test_an_identical_operation_writes_nothing_and_keeps_the_time(repos: Repos) -> None:
    doc_id = repos.docs.create("a.txt", A, scan=SCAN_1)
    title = field("Plan", "filename", content=A)
    operations = [
        lambda: repos.docs.record_move(doc_id, "a.txt", scan=SCAN_2),  # same path
        lambda: repos.docs.record_modification(doc_id, A, scan=SCAN_2),  # same content
        lambda: repos.docs.mark_present(doc_id, scan=SCAN_2),  # not missing
        lambda: repos.docs.set_marker(doc_id, "excluded", False),
    ]
    for operation in operations:
        repos.clock.advance(minutes=1)
        assert operation() is False
    assert len(repos.lines("doc", doc_id)) == 1

    assert repos.docs.set_field(doc_id, "title", title) is True
    assert len(repos.lines("doc", doc_id)) == 2
    repos.clock.advance(minutes=1)
    assert repos.docs.set_field(doc_id, "title", title) is False
    assert len(repos.lines("doc", doc_id)) == 2
    assert repos.docs.mark_missing(doc_id, scan=SCAN_2) is True
    before = repos.lines("doc", doc_id)
    repos.clock.advance(minutes=1)
    assert repos.docs.mark_missing(doc_id, scan=SCAN_3) is False
    assert repos.lines("doc", doc_id) == before


def test_a_record_stored_without_defaults_is_not_rewritten_by_a_no_op(repos: Repos) -> None:
    doc_id = repos.docs.create("a.txt", A, scan=SCAN_1)
    data = doc_data(repos, doc_id)
    for key in ("proposals", "versions", "prequal", "markers"):
        del data[key]
    repos.store.upsert("doc", doc_id, data)
    lines = repos.lines("doc", doc_id)
    assert repos.docs.mark_present(doc_id, scan=SCAN_2) is False
    assert repos.lines("doc", doc_id) == lines


def test_ensure_creates_once_and_rewrites_only_to_repair_the_size(repos: Repos) -> None:
    first = repos.contents.ensure(A, size=5)
    assert first.size == 5
    repos.clock.advance(minutes=1)
    assert repos.contents.ensure(A, size=5).size == 5  # the same size: nothing is written
    assert len(repos.lines("content", A)) == 1
    assert repos.contents.ensure(A, size=999).size == 999  # a migrated record learns its size
    assert repos.contents.get(A).size == 999  # type: ignore[union-attr]
    assert len(repos.lines("content", A)) == 2
    assert len(list(repos.contents.all())) == 1


def test_ensure_keeps_the_fields_when_it_repairs_the_size(repos: Repos) -> None:
    repos.contents.ensure(A, size=0)
    repos.contents.set_field(A, "title", field("T", "fulltext", content=A))
    repos.contents.ensure(A, size=7)
    record = repos.contents.get(A)
    assert record is not None and record.size == 7 and "title" in record.fields


def test_set_failed_keeps_the_first_time_for_the_same_reason(repos: Repos) -> None:
    repos.contents.ensure(A, size=1)
    assert repos.contents.set_failed(A, "encrypted") is True
    repos.clock.advance(minutes=1)
    assert repos.contents.set_failed(A, "encrypted") is False
    record = repos.contents.get(A)
    assert record is not None and record.markers.failed == Failure(
        reason="encrypted", at="2026-12-05T09:00:00.000Z"
    )
    assert repos.contents.set_failed(A, "corrupt") is True
    assert repos.contents.set_failed(A, None) is True
    assert repos.contents.set_failed(A, None) is False
    record = repos.contents.get(A)
    assert record is not None and record.markers.failed is None


def test_embedded_and_prequal_are_stored_and_idempotent(repos: Repos) -> None:
    repos.contents.ensure(A, size=1)
    embedded = {"title": "Plan", "author": "R. Doe", "created": "2026-01-02T03:04:05Z"}
    assert repos.contents.set_prequal(A, None, embedded=embedded) is True
    assert repos.contents.set_prequal(A, None, embedded=dict(embedded)) is False
    stamp = Prequal(producer="tct-prequal@1", at="2026-12-05T09:00:00.000Z")
    assert repos.contents.set_prequal(A, stamp) is True
    assert repos.contents.set_prequal(A, stamp) is False
    record = repos.contents.get(A)
    assert record is not None and record.embedded == embedded and record.prequal == stamp

    doc_id = repos.docs.create("a.txt", A, scan=SCAN_1)
    assert repos.docs.set_prequal(doc_id, stamp) is True
    assert repos.docs.set_prequal(doc_id, stamp) is False
    assert doc_data(repos, doc_id)["prequal"] == {"producer": "tct-prequal@1", "at": stamp.at}


def test_markers_are_set_and_cleared(repos: Repos) -> None:
    doc_id = repos.docs.create("a.txt", A, scan=SCAN_1)
    assert repos.docs.set_marker(doc_id, "excluded", True) is True
    assert repos.docs.set_marker(doc_id, "quarantined", True) is True
    assert doc_data(repos, doc_id)["markers"] == {
        "excluded": True,
        "quarantined": True,
        "trashed": False,
    }
    assert repos.docs.set_marker(doc_id, "excluded", False) is True
    assert doc_data(repos, doc_id)["markers"] == {
        "excluded": False,
        "quarantined": True,
        "trashed": False,
    }


# -- fields ----------------------------------------------------------------------------------------


def test_a_document_holds_only_location_fields_and_a_content_only_the_others(
    repos: Repos,
) -> None:
    doc_id = repos.docs.create("2026-03-14 Plan.docx", A, scan=SCAN_1)
    repos.contents.ensure(A, size=1)
    for source in ("embedded", "excerpt", "fulltext", "local_llm", "local_classifier", "human"):
        with pytest.raises(TctError) as caught:
            repos.docs.set_field(doc_id, "title", field("x", source, content=A))
        assert code_of(caught) == ErrorCode.invalid_argument
    for source in ("filename", "path"):
        with pytest.raises(TctError) as caught:
            repos.contents.set_field(A, "title", field("x", source, content=A))
        assert code_of(caught) == ErrorCode.invalid_argument
    assert repos.docs.set_field(doc_id, "title", field("Plan", "filename", content=A)) is True
    assert repos.contents.set_field(A, "title", field("Plan v2", "embedded", content=A)) is True


def test_the_rules_of_place_field_apply_to_the_stored_records(repos: Repos) -> None:
    repos.contents.ensure(A, size=1)
    repos.contents.set_field(A, "title", field("Human", "human", content=A, producer="user"))
    repos.contents.set_field(A, "title", field("Model", "fulltext", content=A, producer="m"))
    record = repos.contents.get(A)
    assert record is not None
    assert record.fields["title"].value == "Human"
    assert [p.value for p in record.proposals["title"]] == ["Model"]
    # The stored form is JSON all the way down.
    stored = repos.store.get("content", A)
    assert stored is not None
    json.dumps(stored)
    assert stored["proposals"]["title"][0]["source"] == "fulltext"


def test_a_human_edit_on_content_is_seen_by_every_duplicate(repos: Repos) -> None:
    first = repos.docs.create("a.txt", A, scan=SCAN_1)
    second = repos.docs.create("copy/a.txt", A, scan=SCAN_1)
    repos.contents.ensure(A, size=1)
    repos.contents.set_field(A, "title", field("Fixed", "human", content=A))
    content = repos.contents.get(A)
    for doc_id in (first, second):
        doc = repos.docs.get(doc_id)
        assert doc is not None
        assert merged_fields(doc, content)["title"].value == "Fixed"


# -- merging ---------------------------------------------------------------------------------------


def test_merge_takes_the_strongest_source_for_each_field(repos: Repos) -> None:
    doc_id = repos.docs.create("2026-03-14 Plan.docx", A, scan=SCAN_1)
    repos.contents.ensure(A, size=1)
    repos.docs.set_field(doc_id, "title", field("From name", "filename", content=A))
    repos.docs.set_field(doc_id, "date", field("2026-03-14", "filename", content=A))
    repos.contents.set_field(A, "title", field("From file", "embedded", content=A))
    repos.contents.set_field(A, "author", field("R. Doe", "fulltext", content=A))
    doc, content = repos.docs.get(doc_id), repos.contents.get(A)
    assert doc is not None and content is not None
    merged = merged_fields(doc, content)
    assert {name: fv.value for name, fv in merged.items()} == {
        "title": "From file",
        "date": "2026-03-14",
        "author": "R. Doe",
    }
    assert merged["title"].source is FieldSource.embedded
    only_doc = merged_fields(doc, None)
    assert {name: fv.value for name, fv in only_doc.items()} == {
        "title": "From name",
        "date": "2026-03-14",
    }


def _records_with_field(
    doc_field: FieldValue, content_field: FieldValue
) -> tuple[DocumentRecord, ContentRecord]:
    stamp = {"at": "2026-12-05T09:00:00.000Z", "scan": SCAN_1}
    doc = DocumentRecord.model_validate(
        {
            "path": "a.txt",
            "content_id": A,
            "first_seen": stamp,
            "last_change": {"kind": "new", **stamp},
            "fields": {"x": doc_field.model_dump(mode="json")},
        }
    )
    content = ContentRecord.model_validate(
        {"size": 1, "fields": {"x": content_field.model_dump(mode="json")}}
    )
    return doc, content


def test_merge_breaks_a_tie_with_the_newest_time() -> None:
    # Second precision sorts after millisecond precision as text: the times must be parsed.
    older = field("older", "embedded", content=A, at="2026-01-01T00:00:00Z")
    newer = field("newer", "embedded", content=A, at="2026-01-01T00:00:00.001Z")
    assert merged_fields(*_records_with_field(newer, older))["x"].value == "newer"
    assert merged_fields(*_records_with_field(older, newer))["x"].value == "newer"


def test_merge_breaks_a_full_tie_with_the_content_record() -> None:
    at = "2026-01-01T00:00:00Z"
    from_doc = field("doc", "embedded", content=A, at=at)
    from_content = field("content", "embedded", content=A, at=at)
    assert merged_fields(*_records_with_field(from_doc, from_content))["x"].value == "content"


# -- lookups ---------------------------------------------------------------------------------------


def test_the_indexes_cover_missing_documents_by_path_but_not_by_content(repos: Repos) -> None:
    alive = repos.docs.create("a.txt", A, scan=SCAN_1)
    copy = repos.docs.create("copy/a.txt", A, scan=SCAN_1)
    gone = repos.docs.create("gone.txt", B, scan=SCAN_1)
    repos.docs.mark_missing(gone, scan=SCAN_2)
    assert repos.docs.index_by_path() == {"a.txt": alive, "copy/a.txt": copy, "gone.txt": gone}
    assert repos.docs.index_by_content() == {A: sorted([alive, copy])}
    repos.docs.record_move(alive, "moved/a.txt", scan=SCAN_3)
    assert set(repos.docs.index_by_path()) == {"moved/a.txt", "copy/a.txt", "gone.txt"}


def test_two_documents_on_one_path_resolve_to_the_present_one(repos: Repos) -> None:
    gone = repos.docs.create("a.txt", A, scan=SCAN_1)
    repos.docs.mark_missing(gone, scan=SCAN_2)
    present = repos.docs.create("a.txt", B, scan=SCAN_2)
    assert repos.docs.index_by_path() == {"a.txt": present}
    other = repos.docs.create("c.txt", C, scan=SCAN_2)
    repos.docs.record_move(other, "a.txt", scan=SCAN_3)
    # Two present documents: the later id wins, deterministically.
    assert repos.docs.index_by_path()["a.txt"] == max(present, other)


def test_all_lists_documents_sorted_by_id_and_get_returns_none_when_absent(repos: Repos) -> None:
    ids = [repos.docs.create(f"{n}.txt", content_id(n), scan=SCAN_1) for n in range(5)]
    assert [doc_id for doc_id, _ in repos.docs.all()] == sorted(ids)
    assert repos.docs.get("01JGHOST00000000000000000A") is None
    assert repos.contents.get(A) is None


def test_records_round_trip_through_the_files_after_a_reopen(tmp_path: Path) -> None:
    first = make_repos(tmp_path / "base")
    doc_id = first.docs.create("a.txt", A, scan=SCAN_1)
    first.docs.record_modification(doc_id, B, scan=SCAN_2)
    first.contents.ensure(B, size=3)
    first.contents.set_field(B, "title", field("T", "excerpt", content=B, evidence=[]))
    first.store.sync()
    second = make_repos(tmp_path / "base")
    doc = second.docs.get(doc_id)
    assert doc is not None and doc.content_id == B and [v.content_id for v in doc.versions] == [A]
    content = second.contents.get(B)
    assert content is not None and content.fields["title"].value == "T"
    assert dump_record(doc) == doc_data(first, doc_id)


def test_operations_inside_a_batch_write_one_line_per_file(repos: Repos) -> None:
    doc_id = repos.docs.create("a.txt", A, scan=SCAN_1)
    with repos.store.batch():
        repos.docs.record_move(doc_id, "b.txt", scan=SCAN_2)
        repos.docs.mark_missing(doc_id, scan=SCAN_2)
        repos.docs.set_marker(doc_id, "excluded", True)
    doc = repos.docs.get(doc_id)
    assert doc is not None and doc.path == "b.txt" and doc.missing is not None
    assert doc.markers.excluded is True


# -- property: the lineage invariants hold after any operation sequence -----------------------------

_OPS = st.lists(
    st.one_of(
        st.tuples(st.just("move"), st.sampled_from(["a.txt", "b/c.txt", "d.txt", "e/f/g.txt"])),
        st.tuples(st.just("modify"), st.sampled_from([A, B, C])),
        st.tuples(st.just("missing"), st.just("")),
        st.tuples(st.just("present"), st.just("")),
    ),
    max_size=25,
)


@settings(max_examples=50, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(_OPS)
def test_any_sequence_of_operations_keeps_the_lineage_consistent(
    operations: list[tuple[str, str]],
) -> None:
    with tempfile.TemporaryDirectory() as folder:
        repos = make_repos(Path(folder) / "base")
        doc_id = repos.docs.create("a.txt", A, scan=SCAN_1)
        history = [A]
        for step, (kind, argument) in enumerate(operations):
            repos.clock.advance(seconds=1)
            scan = f"scan-{step}"
            if kind == "move":
                repos.docs.record_move(doc_id, argument, scan=scan)
            elif kind == "modify":
                before = repos.docs.get(doc_id)
                assert before is not None
                repos.docs.record_modification(doc_id, argument, scan=scan)
                if argument != before.content_id:
                    history.append(argument)
            elif kind == "missing":
                repos.docs.mark_missing(doc_id, scan=scan)
            else:
                repos.docs.mark_present(doc_id, scan=scan)
            doc = repos.docs.get(doc_id)
            assert doc is not None
            assert [loc.path for loc in doc.locations if loc.until is None] == [doc.path]
            assert [v.content_id for v in doc.versions] + [doc.content_id] == history
            assert doc.first_seen.scan == SCAN_1
