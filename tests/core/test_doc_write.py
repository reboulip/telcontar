"""``doc.set_metadata``, ``doc.set_state``, ``note.save``: a model lowers trust, never raises it."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from telcontar.core.client import InProcessClient
from telcontar.core.commands.doc_write import FieldInput, _problem
from telcontar.core.context import EMBEDDED_JOB_CLIENT
from telcontar.core.errors import ErrorCode, TctError
from tests.support.plans import doc_id
from tests.support.scan import base_of, build_tree, open_client, scan_result, start

MODEL = "mcp:test"


@pytest.fixture
async def client(tct_home: Path) -> AsyncIterator[InProcessClient]:
    async with open_client(tct_home) as instance:
        yield instance


@pytest.fixture
async def kb(client: InProcessClient, tmp_path: Path) -> str:
    base = tmp_path / "base"
    build_tree(base, 4)
    kb_id = await start(client, base)
    await scan_result(client, kb_id)
    return kb_id


async def as_model(client: InProcessClient, method: str, params: dict[str, Any]) -> dict[str, Any]:
    return await client.engine.call(method, params, actor=MODEL)


async def fields_of(client: InProcessClient, kb: str, doc: str) -> dict[str, Any]:
    return (await client.call("doc.get", {"kb": kb, "doc": doc}))["fields"]


def title(value: str, source: str = "fulltext", **extra: Any) -> dict[str, Any]:
    return {"value": value, "source": source, "confidence": 0.9, "producer": "m / skill@1", **extra}


async def test_a_model_writes_a_field_with_its_provenance(client: InProcessClient, kb: str) -> None:
    d = await doc_id(client, kb, "docs/file-0.txt")
    result = await as_model(
        client, "doc.set_metadata", {"kb": kb, "doc": d, "fields": {"summary": title("A summary.")}}
    )
    assert result["fields"] == [{"field": "summary", "changed": True}]
    stored = (await fields_of(client, kb, d))["summary"]
    assert stored["value"] == "A summary." and stored["source"] == "fulltext"
    assert stored["producer"] == "m / skill@1" and stored["confidence"] == 0.9
    log = (await client.call("kb.log", {"kb": kb}))["events"]
    event = next(e for e in log if e["kind"] == "doc.metadata")
    assert event["actor"] == MODEL and event["data"]["fields"] == {"summary": "fulltext"}


@pytest.mark.parametrize(
    ("field", "message"),
    [
        ({"nope": title("x")}, "no field 'nope'"),
        ({"type": title("facture")}, "report"),  # the valid types are listed
        ({"type": {"value": "facture", "source": "human"}}, "no document type 'facture'"),
        ({"type": title(["report"])}, "no document type"),  # type: ignore[arg-type]
        ({"summary": {"value": "x", "source": "fulltext", "producer": "m"}}, "confidence"),
        ({"summary": {"value": "x", "source": "fulltext", "confidence": 0.5}}, "producer"),
    ],
)
async def test_a_bad_field_writes_nothing(
    client: InProcessClient, kb: str, field: dict[str, Any], message: str
) -> None:
    d = await doc_id(client, kb, "docs/file-0.txt")
    good = {"summary": title("fine")} if "summary" not in field else {}
    with pytest.raises(TctError) as caught:
        await as_model(
            client, "doc.set_metadata", {"kb": kb, "doc": d, "fields": {**good, **field}}
        )
    assert caught.value.code == ErrorCode.invalid_argument
    assert message in caught.value.data["errors"][0]["message"]
    assert "summary" not in await fields_of(client, kb, d) or good == {}


def test_a_field_that_needs_evidence_is_refused_without_it() -> None:
    profile = SimpleNamespace(
        doc=SimpleNamespace(fields={"title": SimpleNamespace(evidence_required=True)})
    )
    bare = FieldInput.model_validate(title("T"))
    assert "needs evidence" in (_problem(profile, "title", bare) or "")
    backed = FieldInput.model_validate(
        title("T", evidence=[{"fragment": "sha256:x#page=1", "quote": "T"}])
    )
    assert _problem(profile, "title", backed) is None


async def test_a_human_value_comes_from_a_person_or_the_chat_never_a_headless_run(
    client: InProcessClient, kb: str
) -> None:
    d = await doc_id(client, kb, "docs/file-0.txt")
    human = {"summary": {"value": "Mine", "source": "human"}}
    with pytest.raises(TctError) as caught:  # a headless embedded run has no user to relay
        await client.engine.call(
            "doc.set_metadata",
            {"kb": kb, "doc": d, "fields": human},
            actor=f"mcp:{EMBEDDED_JOB_CLIENT}",
        )
    assert caught.value.code == ErrorCode.approval_required
    assert "summary" not in await fields_of(client, kb, d)
    # Gate G4 (AL10): the model relays what the user just said in the chat, with no form.
    await as_model(client, "doc.set_metadata", {"kb": kb, "doc": d, "fields": human})
    stored = (await fields_of(client, kb, d))["summary"]
    assert stored["source"] == "human" and stored["producer"] == "chat"
    log = (await client.call("kb.log", {"kb": kb}))["events"]
    assert next(e for e in log if e["kind"] == "doc.metadata")["data"]["via"] == "chat"
    await client.call(
        "doc.set_metadata", {"kb": kb, "doc": d, "fields": human}
    )  # in-process = a person
    stored = (await fields_of(client, kb, d))["summary"]
    assert stored["source"] == "human" and stored["confidence"] == 1.0


async def test_a_human_value_is_never_overwritten_by_a_model(
    client: InProcessClient, kb: str
) -> None:
    d = await doc_id(client, kb, "docs/file-0.txt")
    await client.call(
        "doc.set_metadata",
        {"kb": kb, "doc": d, "fields": {"summary": {"value": "Mine", "source": "human"}}},
    )
    await as_model(
        client, "doc.set_metadata", {"kb": kb, "doc": d, "fields": {"summary": title("Theirs")}}
    )
    detail = (await client.call("doc.get", {"kb": kb, "doc": d}))["fields"]["summary"]
    assert detail["value"] == "Mine"


async def test_via_elicitation_is_accepted_only_from_the_mcp_actor(
    client: InProcessClient, kb: str
) -> None:
    d = await doc_id(client, kb, "docs/file-0.txt")
    human = {"summary": {"value": "Mine", "source": "human"}}
    params = {"kb": kb, "doc": d, "fields": human, "via": "elicitation"}
    await as_model(client, "doc.set_metadata", params)
    assert (await fields_of(client, kb, d))["summary"]["source"] == "human"
    log = (await client.call("kb.log", {"kb": kb}))["events"]
    assert next(e for e in log if e["kind"] == "doc.metadata")["data"]["via"] == "elicitation"
    with pytest.raises(TctError):  # another non-person actor, same flag
        await client.engine.call("doc.set_metadata", params, actor="system")


async def test_a_model_lowers_trust_but_cannot_raise_it(client: InProcessClient, kb: str) -> None:
    d = await doc_id(client, kb, "docs/file-0.txt")
    base = {"kb": kb, "doc": d}
    await as_model(client, "doc.set_state", {**base, "state": "exclude", "reason": "noise"})
    await as_model(client, "doc.set_state", {**base, "state": "quarantine", "reason": "odd"})
    markers = (await client.call("doc.get", base))["markers"]
    assert markers["excluded"] and markers["quarantined"]
    for state in ("include", "release", "validate"):
        with pytest.raises(TctError) as caught:
            await as_model(client, "doc.set_state", {**base, "state": state})
        assert caught.value.code == ErrorCode.approval_required, state
    assert (await client.call("doc.get", base))["markers"]["excluded"]
    await client.call("doc.set_state", {**base, "state": "include"})
    await client.call("doc.set_state", {**base, "state": "release"})
    markers = (await client.call("doc.get", base))["markers"]
    assert not markers["excluded"] and not markers["quarantined"]
    kinds = [
        e["data"]["state"]
        for e in (await client.call("kb.log", {"kb": kb}))["events"]
        if e["kind"] == "doc.state"
    ]
    assert sorted(kinds) == ["exclude", "include", "quarantine", "release"]


async def test_validate_makes_the_current_values_human(client: InProcessClient, kb: str) -> None:
    d = await doc_id(client, kb, "docs/file-0.txt")
    await as_model(
        client, "doc.set_metadata", {"kb": kb, "doc": d, "fields": {"summary": title("S")}}
    )
    before = await fields_of(client, kb, d)
    assert any(f["source"] != "human" for f in before.values())
    result = await client.call("doc.set_state", {"kb": kb, "doc": d, "state": "validate"})
    assert result["changed"]
    after = await fields_of(client, kb, d)
    assert after.keys() == before.keys() and all(f["source"] == "human" for f in after.values())
    assert after["summary"]["value"] == "S"


async def test_a_missing_document_cannot_be_written(client: InProcessClient, kb: str) -> None:
    with pytest.raises(TctError) as caught:
        await as_model(
            client,
            "doc.set_state",
            {"kb": kb, "doc": "nope/none.txt", "state": "exclude"},
        )
    assert caught.value.code == ErrorCode.invalid_argument


# -- notes and memory ---------------------------------------------------------------------------


async def test_a_note_is_a_new_file_and_never_overwrites(client: InProcessClient, kb: str) -> None:
    base = base_of(client, kb).root
    first = await as_model(
        client, "note.save", {"kb": kb, "kind": "note", "text": "one", "name": "plan"}
    )
    second = await as_model(
        client, "note.save", {"kb": kb, "kind": "note", "text": "two", "name": "plan"}
    )
    assert first["path"] == ".tct/notes/plan.md" and second["path"] == ".tct/notes/plan (2).md"
    assert (base / first["path"]).read_text() == "one" and (
        base / second["path"]
    ).read_text() == "two"
    for bad in ("../x", "a/b", ".hidden", "x" * 150, "con.", "a..b"):
        with pytest.raises(TctError):
            await as_model(
                client, "note.save", {"kb": kb, "kind": "note", "text": "t", "name": bad}
            )
    default = await as_model(client, "note.save", {"kb": kb, "kind": "note", "text": "t"})
    assert default["path"].startswith(".tct/notes/note-")
    kinds = {e["kind"] for e in (await client.call("kb.log", {"kb": kb}))["events"]}
    assert "note.saved" in kinds


async def test_the_memory_grows_by_entries_and_is_readable(
    client: InProcessClient, kb: str
) -> None:
    assert (await client.call("kb.memory", {"kb": kb}))["text"] == ""
    await as_model(
        client, "note.save", {"kb": kb, "kind": "memory", "text": "Never move invoices."}
    )
    await as_model(
        client, "note.save", {"kb": kb, "kind": "memory", "text": "Dates are day-first."}
    )
    text = (await client.call("kb.memory", {"kb": kb}))["text"]
    assert "Never move invoices." in text and "Dates are day-first." in text
    assert text.count("## ") == 2 and MODEL in text
    with pytest.raises(TctError):
        await as_model(client, "note.save", {"kb": kb, "kind": "memory", "text": "x" * 4001})
    kinds = [e["kind"] for e in (await client.call("kb.log", {"kb": kb}))["events"]]
    assert kinds.count("memory.added") == 2
