"""BL54, ADR-46: validating a bundle moves its files at once, and only the files of that bundle."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from telcontar.core.client import InProcessClient
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.userconfig import UserConfig
from tests.support.scan import base_of, open_client, put, scan_result, start


@pytest.fixture
async def client(tct_home: Path) -> AsyncIterator[InProcessClient]:
    async with open_client(tct_home) as instance:
        yield instance


@pytest.fixture
async def kb(client: InProcessClient, tmp_path: Path) -> str:
    base = tmp_path / "base"
    for name in ("plan v1", "plan v2", "plan v2 copy", "note", "note copy"):
        put(base, f"in/{name}.txt", f"the text of {name.removesuffix(' copy')}")
    kb_id = await start(client, base)
    await scan_result(client, kb_id)
    return kb_id


def plan_bundle() -> dict[str, Any]:
    return {
        "subject": "The plan",
        "members": [
            {"doc": "in/plan v2.txt", "role": "canonical"},
            {"doc": "in/plan v2 copy.txt", "role": "duplicate"},
            {"doc": "in/plan v1.txt", "role": "superseded"},
        ],
        "relations": [{"type": "SUPERSEDES", "from": "in/plan v2.txt", "to": "in/plan v1.txt"}],
    }


def note_bundle() -> dict[str, Any]:
    return {
        "subject": "The note",
        "members": [
            {"doc": "in/note.txt", "role": "canonical"},
            {"doc": "in/note copy.txt", "role": "duplicate"},
        ],
    }


async def proposed(client: InProcessClient, kb: str, wire: dict[str, Any]) -> str:
    made = await client.engine.call("bundle.upsert", {"kb": kb, **wire}, actor="mcp:test")
    return str(made["bundle_id"])


async def act(
    client: InProcessClient, kb: str, view: str, id: str, action: str, **args: Any
) -> Any:
    wire = {"kb": kb, "view": view, "id": id, "action": action, "args": args}
    return (await client.call("view.act", wire))["then"]


def left(client: InProcessClient, kb: str) -> set[str]:
    root = base_of(client, kb).root
    return {p.relative_to(root).as_posix() for p in root.rglob("*.txt") if ".tct" not in p.parts}


async def test_the_list_moves_the_validated_bundles_only_and_undo_brings_all_back(
    client: InProcessClient, kb: str
) -> None:
    before = left(client, kb)
    plan, note = [await proposed(client, kb, b) for b in (plan_bundle(), note_bundle())]
    choices = [
        {"doc_id": plan, "action": "accept", "value": "validated"},
        {"doc_id": note, "action": "change", "value": "rejected"},
    ]
    then = await act(client, kb, "bundles", "current", "decide", decisions=choices)
    assert (then["trashed"], then["archived"], then["approval_required"]) == (1, 1, False)
    assert (await client.job_wait(then["job_id"]))["state"] == "succeeded"
    moved = {"in/plan v2 copy.txt", "in/plan v1.txt"}
    assert left(client, kb) == before - moved | {"_archive/in/plan v1.txt"}
    shown = await client.call("bundle.get", {"kb": kb, "bundle_id": plan})
    copy = next(m for m in shown["members"] if m["role"] == "duplicate")
    assert (copy["action"], copy["path"]) == ("gone", "in/plan v2 copy.txt")
    await client.call("plan.undo", {"kb": kb, "plan_id": then["plan_id"]})
    assert left(client, kb) == before

    # undone: the same bundle, validated again, moves its files again
    again = await act(client, kb, "bundle", plan, "save", status="validated")
    assert (again["trashed"], again["archived"]) == (1, 1)


@pytest.mark.parametrize("status", ["proposed", "rejected"])
async def test_a_bundle_that_is_not_validated_moves_nothing(
    client: InProcessClient, kb: str, status: str
) -> None:
    bundle = await proposed(client, kb, note_bundle())
    then = await act(client, kb, "bundle", bundle, "save", status=status)
    assert then["plan_id"] is None and then["trashed"] == 0


async def test_a_bundle_validated_before_waits_for_its_own_gesture(
    client: InProcessClient, kb: str
) -> None:
    await client.call("bundle.upsert", {"kb": kb, **plan_bundle(), "status": "validated"})
    note = await proposed(client, kb, note_bundle())
    then = await act(client, kb, "bundle", note, "save", status="validated")
    assert (then["trashed"], then["archived"]) == (1, 0)


async def test_a_file_that_another_bundle_keeps_stays(client: InProcessClient, kb: str) -> None:
    other = note_bundle()
    other["members"][0]["doc"] = "in/plan v2 copy.txt"
    await proposed(client, kb, other)
    plan = await proposed(client, kb, plan_bundle())
    then = await act(client, kb, "bundle", plan, "save", status="validated")
    assert (then["trashed"], then["archived"], then["kept_elsewhere"]) == (0, 1, 1)
    assert not then["approval_required"]


async def test_always_asks_and_a_model_moves_nothing(client: InProcessClient, kb: str) -> None:
    client.engine.config = UserConfig.model_validate({"approval": {"mode": "always"}})
    before = left(client, kb)
    note = await proposed(client, kb, note_bundle())
    then = await act(client, kb, "bundle", note, "save", status="validated")
    assert then["approval_required"] and then["job_id"] is None and then["plan_id"]
    assert left(client, kb) == before
    with pytest.raises(TctError) as caught:
        await client.engine.call("bundle.apply", {"kb": kb, "bundle_id": note}, actor="mcp:test")
    assert caught.value.code == ErrorCode.approval_required


async def test_a_bundle_changed_since_it_was_shown_is_not_validated(
    client: InProcessClient, kb: str
) -> None:
    before = left(client, kb)
    note = await proposed(client, kb, note_bundle())
    row = (await client.call("bundle.review", {"kb": kb}))["rows"][0]
    wider = note_bundle()
    wider["members"].append({"doc": "in/plan v2.txt", "role": "duplicate"})
    await proposed(client, kb, {**wider, "bundle_id": note})
    answer = {"doc_id": note, "action": "accept", "value": "validated", "seen": row["seen"]}
    then = await act(client, kb, "bundles", "current", "decide", decisions=[answer])
    assert then["plan_id"] is None and left(client, kb) == before
    answer["seen"] = (await client.call("bundle.review", {"kb": kb}))["rows"][0]["seen"]
    then = await act(client, kb, "bundles", "current", "decide", decisions=[answer])
    assert then["trashed"] == 2


@pytest.mark.parametrize("mode", ["never", "policy"])
async def test_the_last_copy_never_goes_to_the_trash(
    client: InProcessClient, kb: str, mode: str
) -> None:
    client.engine.config = UserConfig.model_validate({"approval": {"mode": mode}})
    note = await proposed(client, kb, note_bundle())
    (base_of(client, kb).root / "in/note.txt").unlink()  # by hand, and no scan since
    shown = await client.call("bundle.get", {"kb": kb, "bundle_id": note})
    assert {m["action"] for m in shown["members"]} == {"keep"}
    then = await act(client, kb, "bundle", note, "save", status="validated")
    assert (then["plan_id"], then["lead_gone"]) == (None, 1)
    assert "in/note copy.txt" in left(client, kb)
