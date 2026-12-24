"""Plans made only of the user's own decisions run without another approval (ADR-40), in every
mode except ``always``; anything else in the plan, or a decision that changed, waits for a
person."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from telcontar.core.client import InProcessClient
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.userconfig import UserConfig
from tests.support.plans import apply_plan, doc_id, make_plan, preview, stored
from tests.support.scan import LONG_AGO, base_of, open_client, put, scan_result, start


@pytest.fixture
async def client(tct_home: Path) -> AsyncIterator[InProcessClient]:
    async with open_client(tct_home) as instance:  # the default mode: policy, no policy in force
        yield instance


@pytest.fixture
async def kb(client: InProcessClient, tmp_path: Path) -> str:
    base = tmp_path / "base"
    for name in ("charter", "old draft", "copy note"):
        put(base, f"work/{name}.txt", f"the {name} of the project")
    put(base, "in/plan v2.txt", "the plan, second version")
    put(base, "in/plan v1.txt", "the plan, first version")
    kb_id = await start(client, base)
    await scan_result(client, kb_id)
    return kb_id


async def chosen(client: InProcessClient, kb: str, **values: float) -> None:
    """The model values the documents, then the user accepts every proposal."""
    items = [
        {"doc": f"work/{name}.txt", "value": value, "justification": "because"}
        for name, value in values.items()
    ]
    await client.call("capitalise.set", {"kb": kb, "items": items})
    page = await client.call("capitalise.page", {"kb": kb})
    decisions = [
        {"doc_id": r["doc_id"], "action": "accept", "value": r["proposal"]["disposition"]}
        for r in page["rows"]
        if r["proposal"]
    ]
    await client.call("capitalise.decide", {"kb": kb, "decisions": decisions})


async def bundle(client: InProcessClient, kb: str, status: str) -> None:
    wire: dict[str, Any] = {
        "kb": kb,
        "subject": "The plan",
        "members": [
            {"doc": "in/plan v2.txt", "role": "canonical"},
            {"doc": "in/plan v1.txt", "role": "superseded", "why": "older"},
        ],
        "relations": [{"type": "SUPERSEDES", "from": "in/plan v2.txt", "to": "in/plan v1.txt"}],
        "status": status,
    }
    if status == "validated":
        await client.call("bundle.upsert", wire)  # in process: the user
    else:
        await client.engine.call("bundle.upsert", wire, actor="mcp:test")


async def test_the_users_capitalisation_choices_run_at_once_and_undo(
    client: InProcessClient, kb: str
) -> None:
    await chosen(client, kb, **{"old draft": 0.3, "copy note": 0.05})
    made = await client.call("capitalise.plan", {"kb": kb, "rationale": "tidy"})
    shown = await preview(client, kb, made["plan_id"])
    assert shown["approval"] == {"mode": "policy", "required": False, "decided": True}
    job = await apply_plan(client, kb, made["plan_id"], shown["confirm_token"])  # no approval
    assert job["state"] == "succeeded", job
    approval = stored(client, kb, made["plan_id"]).approval
    assert (approval["by"], approval["via"]) == ("decisions", "decided")
    root = base_of(client, kb).root
    assert (root / "_archive/work/old draft.txt").is_file()
    assert not (root / "work/copy note.txt").exists()
    undone = await client.call("plan.undo", {"kb": kb, "plan_id": made["plan_id"]})
    assert undone["counts"]["reverted"] == 2
    assert (root / "work/old draft.txt").is_file() and (root / "work/copy note.txt").is_file()


async def test_always_asks_even_for_the_users_decisions(client: InProcessClient, kb: str) -> None:
    client.engine.config = UserConfig.model_validate({"approval": {"mode": "always"}})
    await chosen(client, kb, **{"copy note": 0.05})
    made = await client.call("capitalise.plan", {"kb": kb, "rationale": "tidy"})
    assert (await preview(client, kb, made["plan_id"]))["approval"]["required"] is True
    with pytest.raises(TctError) as caught:
        await apply_plan(client, kb, made["plan_id"])
    assert caught.value.code == ErrorCode.approval_required


async def test_a_bundle_the_user_validated_archives_its_old_version(
    client: InProcessClient, kb: str
) -> None:
    old = await doc_id(client, kb, "in/plan v1.txt")
    ops = [{"op": "archive", "doc": old, "dest": "_archive/in"}]
    await bundle(client, kb, "proposed")  # the model's proposal decides nothing
    proposed = await make_plan(client, kb, ops)
    assert (await preview(client, kb, proposed))["approval"]["required"] is True
    await bundle(client, kb, "validated")
    decided = await make_plan(client, kb, ops)
    assert (await preview(client, kb, decided))["approval"]["decided"] is True
    elsewhere = await make_plan(client, kb, [{**ops[0], "dest": "_archive"}])
    assert (await preview(client, kb, elsewhere))["approval"]["required"] is True


async def twins(client: InProcessClient, kb: str) -> dict[str, Any]:
    """The user validates {charter canonical, copy note duplicate}; return the approval of a plan
    that trashes the copy note."""
    members = [
        {"doc": "work/charter.txt", "role": "canonical"},
        {"doc": "work/copy note.txt", "role": "duplicate"},
    ]
    wire = {"kb": kb, "subject": "The charter", "members": members, "status": "validated"}
    await client.call("bundle.upsert", wire)  # in process: the user
    return await trash_copy(client, kb)


async def trash_copy(client: InProcessClient, kb: str) -> dict[str, Any]:
    copy = await doc_id(client, kb, "work/copy note.txt")
    trash = [{"op": "trash", "doc": copy, "reason": "bundle_duplicate"}]
    approval: dict[str, Any] = (await preview(client, kb, await make_plan(client, kb, trash)))[
        "approval"
    ]
    return approval


@pytest.mark.parametrize("edited", ["work/copy note.txt", "work/charter.txt"])
async def test_a_validated_bundle_decides_only_the_texts_the_user_saw(
    client: InProcessClient, kb: str, edited: str
) -> None:
    assert (await twins(client, kb))["required"] is False
    put(base_of(client, kb).root, edited, "a new text, never validated", mtime=LONG_AGO + 50)
    await scan_result(client, kb)
    assert (await trash_copy(client, kb))["required"] is True
    assert (await twins(client, kb))["required"] is False  # validated again: the new texts


async def test_a_bundle_validated_before_its_texts_were_recorded_needs_a_new_validation(
    client: InProcessClient, kb: str
) -> None:
    await twins(client, kb)
    records = base_of(client, kb).records
    for bundle_id, data in list(records.live("bundle")):  # as a bundle validated before RV6
        old = [{k: v for k, v in m.items() if k != "content_id"} for m in data["members"]]
        records.upsert("bundle", bundle_id, {**data, "members": old})
    records.flush()
    assert (await trash_copy(client, kb))["required"] is True
    assert (await twins(client, kb))["required"] is False


async def test_anything_else_in_the_plan_waits_for_a_person(
    client: InProcessClient, kb: str
) -> None:
    await chosen(client, kb, **{"copy note": 0.05})
    copy = await doc_id(client, kb, "work/copy note.txt")
    charter = await doc_id(client, kb, "work/charter.txt")
    trash = {"op": "trash", "doc": copy, "reason": "no_capitalisation_value"}
    mixed = await make_plan(client, kb, [trash, {"op": "move", "doc": charter, "dest_dir": "keep"}])
    assert (await preview(client, kb, mixed))["approval"]["required"] is True
    other = await make_plan(client, kb, [{**trash, "doc": charter}])  # never judged of no value
    assert (await preview(client, kb, other))["approval"]["required"] is True


async def test_a_decision_changed_after_the_preview_stops_the_apply(
    client: InProcessClient, kb: str
) -> None:
    await chosen(client, kb, **{"copy note": 0.05})
    made = await client.call("capitalise.plan", {"kb": kb, "rationale": "tidy"})
    shown = await preview(client, kb, made["plan_id"])
    assert shown["approval"]["decided"] is True
    copy = await doc_id(client, kb, "work/copy note.txt")
    keep = [{"doc_id": copy, "action": "change", "value": "reference"}]
    await client.call("capitalise.decide", {"kb": kb, "decisions": keep})
    with pytest.raises(TctError) as caught:  # judged again at apply, with the token of the preview
        await apply_plan(client, kb, made["plan_id"], shown["confirm_token"])
    assert caught.value.code == ErrorCode.approval_required
    assert (base_of(client, kb).root / "work/copy note.txt").is_file()
