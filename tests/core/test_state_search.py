"""``search``: the full-text index over field values, fragments and notes."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from telcontar.core.client import InProcessClient
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.state import search as index
from tests.support.plans import doc_id
from tests.support.scan import base_of, open_client, put, scan_result, start

SUMMARY = {
    "value": "Quarterly reconciliation of the supplier ledger",
    "source": "fulltext",
    "confidence": 0.9,
    "producer": "m / s@1",
}


@pytest.fixture
async def client(tct_home: Path) -> AsyncIterator[InProcessClient]:
    async with open_client(tct_home) as instance:
        yield instance


@pytest.fixture
async def kb(client: InProcessClient, tmp_path: Path) -> str:
    base = tmp_path / "base"
    put(base, "notes/plan.txt", "The zebra migration plan covers the autumn schedule. " * 4)
    put(base, "notes/other.txt", "Nothing about animals here, only invoices and accounting. " * 4)
    kb_id = await start(client, base)
    await scan_result(client, kb_id)
    return kb_id


async def find(client: InProcessClient, kb: str, query: str, actor: str = "mcp:test") -> Any:
    return await client.engine.call("kb.search", {"kb": kb, "query": query}, actor=actor)


async def test_a_text_is_found_after_the_scan_and_the_hit_shows_the_passage(
    client: InProcessClient, kb: str
) -> None:
    (first,) = (await find(client, kb, "zebra"))["hits"]  # nobody has read the document
    assert "zebra migration plan" in first["snippet"] and len(first["snippet"]) <= 400
    read = await client.call("doc.text", {"kb": kb, "doc": "notes/plan.txt"})
    (hit,) = (await find(client, kb, "zebra"))["hits"]
    assert hit["kind"] == "fragment" and hit["path"] == "notes/plan.txt"
    assert hit["fragment_id"] == read["fragments"][0]["fragment_id"] and hit["locator"] == "block=1"
    assert hit["doc_id"] == read["doc_id"]


@pytest.mark.parametrize(
    ("written", "asked"),
    [
        ("les badgeuses", "badgeuse"),
        ("une badgeuse", "badgeuses"),
        ("le journal", "journaux"),
        ("les congés", "congé"),
        ("the policies", "policy"),
        ("die Verträge", "Vertrag"),
    ],
)
async def test_word_endings_do_not_matter(
    client: InProcessClient, kb: str, written: str, asked: str
) -> None:
    put(base_of(client, kb).root, "ending.txt", written)
    await scan_result(client, kb)
    assert [h["path"] for h in (await find(client, kb, asked))["hits"]] == ["ending.txt"]


async def test_the_exact_word_comes_first_and_a_code_or_a_short_word_stays_exact(
    client: InProcessClient, kb: str
) -> None:
    root = base_of(client, kb).root
    put(root, "a.txt", "la rubrique des badgeuses REF12345 lots")
    put(root, "b.txt", "la rubrique des badgeuse REF123 lot")
    await scan_result(client, kb)

    async def paths(query: str) -> list[str]:
        return [h["path"] for h in (await find(client, kb, query))["hits"]]

    assert await paths("badgeuse") == ["b.txt", "a.txt"]
    assert await paths("badgeuses") == ["a.txt", "b.txt"]
    assert await paths("REF123") == ["b.txt"] and await paths("lot") == ["b.txt"]


async def test_a_cancelled_reading_of_the_texts_goes_on_at_the_next_scan(
    client: InProcessClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from telcontar.core.extraction import fragments

    base = tmp_path / "two"
    put(base, "a.txt", "zebra one")
    put(base, "b.txt", "zebra two")
    kb = await start(client, base)
    real = fragments.content_fragments

    def cancel(*args: Any, **kwargs: Any) -> Any:
        (job,) = [j for j in client.engine.jobs.jobs(kb) if j["state"] == "running"]
        client.engine.jobs.cancel(job["job_id"])
        return real(*args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(fragments, "content_fragments", cancel)
        assert (await scan_result(client, kb))["counts"]["new"] == 2  # the scan itself is whole
    assert len((await find(client, kb, "zebra"))["hits"]) == 1
    await scan_result(client, kb)
    assert len((await find(client, kb, "zebra"))["hits"]) == 2


@pytest.mark.parametrize(
    ("settings", "shown"),
    [
        ({}, True),
        ({"egress": {"mode": "local_only"}}, False),
        ({"sensitivity": {"enabled": True, "pii": {"email": "mask"}}}, False),
        ({"sensitivity": {"enabled": True, "pii": {"iban": "block"}}}, True),
    ],
)
async def test_a_passage_follows_the_egress_policy_and_is_logged(
    client: InProcessClient, kb: str, settings: dict[str, Any], shown: bool
) -> None:
    from telcontar.core.userconfig import UserConfig

    put(base_of(client, kb).root, "mail.txt", "The pelican contract. Write to ada@example.org.")
    await scan_result(client, kb)
    client.engine.config = UserConfig.model_validate(settings)
    (hit,) = (await find(client, kb, "pelican"))["hits"]
    assert (hit["snippet"] is not None) is shown
    rows = [tuple(r) for r in base_of(client, kb).state.query("SELECT chars, reason FROM egress")]
    assert rows == ([(len(hit["snippet"]), "search")] if shown else [])
    (local,) = (await find(client, kb, "pelican", actor="cli"))["hits"]
    assert "pelican" in local["snippet"]


async def test_a_field_value_is_found_with_a_snippet_and_follows_its_changes(
    client: InProcessClient, kb: str
) -> None:
    d = await doc_id(client, kb, "notes/other.txt")
    write = {"kb": kb, "doc": d, "fields": {"summary": SUMMARY}}
    await client.engine.call("doc.set_metadata", write, actor="mcp:test")
    (hit,) = (await find(client, kb, "reconciliation ledger"))["hits"]
    assert (
        hit["kind"] == "content"
        and hit["locator"] == "summary"
        and hit["path"] == "notes/other.txt"
    )
    assert "reconciliation" in hit["snippet"]
    new = {**SUMMARY, "value": "Annual audit of travel costs"}
    await client.engine.call(
        "doc.set_metadata", {**write, "fields": {"summary": new}}, actor="mcp:test"
    )
    assert (await find(client, kb, "reconciliation"))["hits"] == []
    assert len((await find(client, kb, "audit"))["hits"]) == 1


async def test_every_word_must_match_and_accents_and_case_are_ignored(
    client: InProcessClient, kb: str
) -> None:
    await client.call("doc.text", {"kb": kb, "doc": "notes/plan.txt"})
    assert len((await find(client, kb, "ZEBRA autumn"))["hits"]) == 1
    assert (await find(client, kb, "zebra winter"))["hits"] == []
    assert (
        len((await find(client, kb, 'zébra "autumn" AND OR NEAR'))["hits"]) == 0
    )  # operators are words
    assert len((await find(client, kb, 'zebra" autumn'))["hits"]) == 1  # a stray quote is dropped


async def test_a_query_without_a_word_is_refused(client: InProcessClient, kb: str) -> None:
    with pytest.raises(TctError) as caught:
        await find(client, kb, "*** ---")
    assert caught.value.code == ErrorCode.invalid_argument


async def test_notes_and_the_memory_are_found_and_follow_their_files(
    client: InProcessClient, kb: str
) -> None:
    root = base_of(client, kb).root
    await client.call(
        "note.save", {"kb": kb, "kind": "note", "text": "Call the narwhal supplier", "name": "n1"}
    )
    await client.call(
        "note.save", {"kb": kb, "kind": "memory", "text": "Always keep the walrus files"}
    )
    (note,) = (await find(client, kb, "narwhal"))["hits"]
    assert note["kind"] == "note" and note["path"] == ".tct/notes/n1.md" and note["doc_id"] is None
    assert "narwhal" in note["snippet"]
    assert [h["path"] for h in (await find(client, kb, "walrus"))["hits"]] == [".tct/memory.md"]
    state, tct = base_of(client, kb).state, base_of(client, kb).layout.tct
    assert not index.notes_changed(state, tct)  # a search with no change needs no write lock
    (root / ".tct/notes/n1.md").write_text("Call the dolphin supplier", encoding="utf-8")
    assert index.notes_changed(state, tct)
    assert (await find(client, kb, "narwhal"))["hits"] == []
    assert len((await find(client, kb, "dolphin"))["hits"]) == 1
    (root / ".tct/notes/n1.md").unlink()
    assert (await find(client, kb, "dolphin"))["hits"] == []


async def test_a_note_that_is_a_symlink_or_too_big_is_not_indexed(
    client: InProcessClient, kb: str, tmp_path: Path
) -> None:
    root = base_of(client, kb).root
    notes = root / ".tct/notes"
    notes.mkdir(parents=True, exist_ok=True)
    (notes / "big.md").write_text("pelican " + "x" * index.MAX_NOTE_BYTES, encoding="utf-8")
    outside = tmp_path / "outside.md"
    outside.write_text("pelican outside", encoding="utf-8")
    try:
        (notes / "link.md").symlink_to(outside)
    except OSError:
        pytest.skip("no symlinks on this system")
    assert (await find(client, kb, "pelican"))["hits"] == []


async def test_a_missing_document_has_no_hits(client: InProcessClient, kb: str) -> None:
    await client.call("doc.text", {"kb": kb, "doc": "notes/plan.txt"})
    (base_of(client, kb).root / "notes/plan.txt").unlink()
    await scan_result(client, kb)
    assert (await find(client, kb, "zebra"))["hits"] == []


async def test_a_rebuild_refills_the_index(client: InProcessClient, kb: str) -> None:
    await client.call("doc.text", {"kb": kb, "doc": "notes/plan.txt"})
    d = await doc_id(client, kb, "notes/other.txt")
    await client.engine.call(
        "doc.set_metadata", {"kb": kb, "doc": d, "fields": {"summary": SUMMARY}}, actor="mcp:test"
    )
    await client.call(
        "note.save", {"kb": kb, "kind": "note", "text": "a narwhal note", "name": "n"}
    )
    before = await find(client, kb, "zebra")
    await client.call("kb.rebuild", {"kb": kb})
    assert (await find(client, kb, "zebra"))["hits"] == before["hits"]
    assert len((await find(client, kb, "reconciliation"))["hits"]) == 1
    assert len((await find(client, kb, "narwhal"))["hits"]) == 1


async def test_a_first_search_refills_only_an_index_the_scans_did_not_keep(
    client: InProcessClient, kb: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    # G3 R-04: a needless refill of a 2,000-document base made the first search take minutes
    await client.call("doc.text", {"kb": kb, "doc": "notes/plan.txt"})
    state, calls, real = base_of(client, kb).state, [], index.refill
    monkeypatch.setattr(index, "refill", lambda kb, lock: calls.append(1) or real(kb, lock))
    assert len((await find(client, kb, "zebra"))["hits"]) == 1 and calls == []
    assert state.query("SELECT 1 FROM meta WHERE key = ?", (index.FILLED_KEY,))
    with state.transaction() as conn:  # a state rebuilt from the records: fragments, no marker
        conn.execute("DELETE FROM meta WHERE key = ? OR key LIKE 'sf:%'", (index.FILLED_KEY,))
        conn.execute("DELETE FROM search_fts")
    assert len((await find(client, kb, "zebra"))["hits"]) == 1 and calls == [1]


async def test_local_only_mode_leaves_the_snippets_out_for_a_runtime(
    client: InProcessClient, kb: str
) -> None:
    from telcontar.core.userconfig import UserConfig

    d = await doc_id(client, kb, "notes/other.txt")
    await client.engine.call(
        "doc.set_metadata", {"kb": kb, "doc": d, "fields": {"summary": SUMMARY}}, actor="mcp:test"
    )
    client.engine.config = UserConfig.model_validate({"egress": {"mode": "local_only"}})
    (hit,) = (await find(client, kb, "reconciliation"))["hits"]
    assert hit["snippet"] is None
    (local,) = (await find(client, kb, "reconciliation", actor="cli"))["hits"]
    assert "reconciliation" in local["snippet"]


async def test_a_second_read_of_an_unchanged_text_does_not_touch_the_index(
    client: InProcessClient, kb: str
) -> None:
    await client.call("doc.text", {"kb": kb, "doc": "notes/plan.txt"})
    state = base_of(client, kb).state
    rows = [tuple(r) for r in state.query("SELECT rowid, kind, ref FROM search_fts")]
    await client.call("doc.text", {"kb": kb, "doc": "notes/plan.txt"})
    assert [tuple(r) for r in state.query("SELECT rowid, kind, ref FROM search_fts")] == rows


# -- concepts, entities and knowledge units (Phase 34, AI6) -------------------------------------


async def graph_base(client: InProcessClient, kb: str) -> tuple[Any, dict[str, str]]:
    """The base, with the text of both documents read (so their fragments exist) and some graph
    records written straight into the store (no graph engine is needed to search)."""
    plan = await client.call("doc.text", {"kb": kb, "doc": "notes/plan.txt"})
    other = await client.call("doc.text", {"kb": kb, "doc": "notes/other.txt"})
    base = base_of(client, kb)
    ids = {
        "plan_fragment": plan["fragments"][0]["fragment_id"],
        "other_fragment": other["fragments"][0]["fragment_id"],
        "plan_doc": plan["doc_id"],
        "other_doc": other["doc_id"],
    }
    base.records.upsert(
        "concept",
        "C1",
        {"pref_label": "Zebra migration", "alt_labels": ["Lot Zèbre"], "definition": "The move.",
         "status": "proposed", "concept_type": "work_package"},
    )  # fmt: skip
    base.records.upsert("concept", "C2", {"pref_label": "Zebra duplicate", "status": "rejected"})
    base.records.upsert("concept", "C3", {"pref_label": "Zebra other", "merged_into": "C1"})
    base.records.upsert(
        "entity", "person:ada", {"kind": "person", "name": "Ada Lovelace", "aliases": ["A. L."]}
    )
    for ku_id, statement, extra in (
        ("ku:old", "The zebra migration uses architecture A.", {"replaced_by": "ku:new", "validity": "replaced"}),
        ("ku:new", "The zebra migration uses architecture B.", {"validity": "in_force"}),
    ):  # fmt: skip
        base.records.upsert(
            "ku",
            ku_id,
            {"type": "decision", "statement": statement, "status": "proposed",
             "provenance": {"fragment": ids["plan_fragment"]}, **extra},
        )  # fmt: skip
    base.records.flush()
    return base, ids


async def test_concepts_entities_and_units_are_found_and_say_what_they_are(
    client: InProcessClient, kb: str
) -> None:
    await graph_base(client, kb)
    hits = (await find(client, kb, "zebra"))["hits"]
    by_kind = {(h["kind"], h.get("node_id")) for h in hits}
    assert ("concept", "C1") in by_kind
    assert ("concept", "C2") not in by_kind and ("concept", "C3") not in by_kind  # rejected, merged
    assert {("ku", "ku:old"), ("ku", "ku:new")} <= by_kind
    ada = (await find(client, kb, "lovelace"))["hits"]
    assert [(h["kind"], h["node_id"]) for h in ada] == [("entity", "person:ada")]
    assert (await find(client, kb, "zèbre"))["hits"][0][
        "node_id"
    ] == "C1"  # an alias, accents folded


async def test_a_unit_hit_says_its_validity_its_fragment_and_what_replaced_it(
    client: InProcessClient, kb: str
) -> None:
    _, ids = await graph_base(client, kb)
    units = {
        h["node_id"]: h
        for h in (await find(client, kb, "architecture"))["hits"]
        if h["kind"] == "ku"
    }
    assert (
        units["ku:old"]["validity"] == "replaced" and units["ku:old"]["superseded_by"] == "ku:new"
    )
    assert units["ku:new"]["validity"] == "in_force" and units["ku:new"]["superseded_by"] is None
    assert (
        units["ku:new"]["fragment_id"] == ids["plan_fragment"]
        and units["ku:new"]["doc_id"] == ids["plan_doc"]
    )
    assert units["ku:new"]["path"] == "notes/plan.txt" and units["ku:new"]["locator"] == "block=1"


async def test_mode_any_finds_a_hit_that_all_would_miss(client: InProcessClient, kb: str) -> None:
    await graph_base(client, kb)
    strict = await client.engine.call(
        "kb.search", {"kb": kb, "query": "lovelace zebra"}, actor="mcp:test"
    )
    assert strict["hits"] == []
    loose = await client.engine.call(
        "kb.search", {"kb": kb, "query": "lovelace zebra", "mode": "any"}, actor="mcp:test"
    )
    assert {h["kind"] for h in loose["hits"]} >= {"entity", "concept", "ku"}


async def test_a_superseded_document_says_so_on_every_hit(client: InProcessClient, kb: str) -> None:
    _, ids = await graph_base(client, kb)
    base = base_of(client, kb)
    base.records.upsert(
        "relation",
        "SUPERSEDES|x|other|plan",
        {
            "type": "SUPERSEDES",
            "from": ids["other_doc"],
            "to": ids["plan_doc"],
            "status": "proposed",
        },
    )
    base.records.flush()
    hits = (await find(client, kb, "zebra"))["hits"]
    plan_hits = [h for h in hits if h.get("doc_id") == ids["plan_doc"] and h["kind"] == "fragment"]
    assert plan_hits and all(h["superseded_by"] == ids["other_doc"] for h in plan_hits)
    unit = next(h for h in hits if h.get("node_id") == "ku:new")
    assert unit["superseded_by"] == ids["other_doc"]  # its source document was replaced
    base.records.upsert(
        "relation",
        "SUPERSEDES|x|other|plan",
        {
            "type": "SUPERSEDES",
            "from": ids["other_doc"],
            "to": ids["plan_doc"],
            "status": "rejected",
        },
    )
    base.records.flush()
    assert all(
        h["superseded_by"] is None
        for h in (await find(client, kb, "zebra"))["hits"]
        if h["kind"] == "fragment"
    )


async def test_the_node_rows_follow_the_records_and_survive_a_rebuild(
    client: InProcessClient, kb: str
) -> None:
    base, _ = await graph_base(client, kb)
    assert [h["node_id"] for h in (await find(client, kb, "lovelace"))["hits"]] == ["person:ada"]
    base.records.upsert("entity", "person:ada", {"kind": "person", "name": "Ada Byron"})
    base.records.flush()
    assert (await find(client, kb, "lovelace"))["hits"] == []
    assert [h["node_id"] for h in (await find(client, kb, "byron"))["hits"]] == ["person:ada"]
    await client.call("kb.rebuild", {"kb": kb})
    assert [h["node_id"] for h in (await find(client, kb, "byron"))["hits"]] == ["person:ada"]


async def test_local_only_mode_keeps_unit_and_node_text_from_a_runtime(
    client: InProcessClient, kb: str
) -> None:
    from telcontar.core.userconfig import UserConfig

    await graph_base(client, kb)
    client.engine.config = UserConfig.model_validate({"egress": {"mode": "local_only"}})
    hits = (await find(client, kb, "zebra", "mcp:test"))["hits"]
    assert hits and all(
        h["snippet"] is None for h in hits if h["kind"] in ("ku", "concept", "entity")
    )
    local = (await find(client, kb, "zebra", "cli"))["hits"]
    assert any(h["snippet"] for h in local if h["kind"] == "ku")


async def test_a_unit_whose_document_is_gone_is_not_found(client: InProcessClient, kb: str) -> None:
    await graph_base(client, kb)
    (base_of(client, kb).root / "notes/plan.txt").unlink()
    await client.call("kb.scan", {"kb": kb}) if False else None
    await scan_result(client, kb)
    assert [h for h in (await find(client, kb, "architecture"))["hits"] if h["kind"] == "ku"] == []
