"""AL9: a contradiction is shown only where it changes which document to read, and the surest
bundles are validated in one gesture."""

from pathlib import Path
from typing import Any

import pytest

from telcontar.core.client import InProcessClient
from telcontar.core.errors import ErrorCode, TctError
from tests.core.test_bundles import model, plan_bundle, unit
from tests.support.scan import base_of, open_client, put, scan_result, start


@pytest.fixture
async def client(tct_home: Path):
    async with open_client(tct_home) as instance:
        yield instance


@pytest.fixture
async def kb(client: InProcessClient, tmp_path: Path) -> str:
    for name, text in (("plan v2", "v2"), ("plan v1", "v1"), ("note", "n"), ("copy", "v2")):
        put(tmp_path / "base", f"in/{name}.txt", f"the plan {text}")
    kb_id = await start(client, tmp_path / "base")
    await scan_result(client, kb_id)
    return kb_id


async def ids(client: InProcessClient, kb: str) -> dict[str, str]:
    listed = await client.call("doc.list", {"kb": kb, "limit": 50})
    return {d["path"]: d["doc_id"] for d in listed["items"]}


async def test_only_the_contradictions_that_change_what_to_read_are_shown(
    client: InProcessClient, kb: str
) -> None:
    doc = await ids(client, kb)
    complement = {"doc": "in/note.txt", "role": "complementary"}
    made = await model(
        client,
        "bundle.upsert",
        {"kb": kb, **plan_bundle(), "members": [*plan_bundle()["members"], complement]},
    )
    unit(client, kb, doc["in/plan v2.txt"], "NEW", "we go in May")
    unit(client, kb, doc["in/plan v1.txt"], "OLD", "we go in June")
    unit(client, kb, doc["in/note.txt"], "NOTE", "we go in July")
    records = base_of(client, kb).records
    records.upsert("contradiction", "NEW|OLD", {"kus": ["NEW", "OLD"], "status": "open"})
    records.upsert("contradiction", "NEW|NOTE", {"kus": ["NEW", "NOTE"], "status": "open"})

    shown = await client.call("bundle.get", {"kb": kb, "bundle_id": made["bundle_id"]})
    # the old version is not read: what it says against the new one changes nothing
    assert [c["id"] for c in shown["contradictions"]] == ["NEW|NOTE"] and shown["others"] == 1
    listed = await client.call("contradiction.list", {"kb": kb})
    assert {c["id"]: c["matters"] for c in listed["items"]} == {"NEW|NOTE": True, "NEW|OLD": False}
    checked = (await client.call("kb.check", {"kb": kb}))["findings"]
    found = next(f for f in checked if f["kind"] == "open_contradictions")
    assert [i["ref"] for i in found["items"]] == ["NEW|NOTE"]

    # a unit replaced by another no longer clashes
    records.upsert("ku", "NOTE", {**records.get("ku", "NOTE"), "replaced_by": "NEW"})
    listed = await client.call("contradiction.list", {"kb": kb})
    assert not any(c["matters"] for c in listed["items"])


async def test_the_surest_bundles_come_first_and_are_validated_in_one_gesture(
    client: InProcessClient, kb: str
) -> None:
    copies = {
        "subject": "The plan, twice",
        "members": [
            {"doc": "in/plan v2.txt", "role": "canonical"},
            {"doc": "in/copy.txt", "role": "duplicate"},
        ],
        "confidence": 0.5,
    }
    sure = await model(client, "bundle.upsert", {"kb": kb, **copies})
    unsure = await model(
        client,
        "bundle.upsert",
        {
            "kb": kb,
            "subject": "Notes",
            "members": [
                {"doc": "in/note.txt", "role": "canonical"},
                {"doc": "in/plan v1.txt", "role": "complementary"},
            ],
            "confidence": 0.6,
        },
    )
    asked = {"kb": kb, "view": "bundles", "id": "current"}
    listed = (await model(client, "view.load", asked))["data"]
    assert listed["kind"] == "bundles" and listed["total"] == 2
    assert [(r["doc_id"], r["proposal"]["stage"]) for r in listed["rows"]] == [
        (sure["bundle_id"], "sure"),  # a byte copy: sure whatever the model says
        (unsure["bundle_id"], None),
    ]
    assert listed["rows"][0]["alternatives"] == [
        {"value": "duplicate", "label": "in/copy.txt", "confidence": None}
    ]

    decisions: list[dict[str, Any]] = [{"doc_id": sure["bundle_id"], "action": "accept"}]
    with pytest.raises(TctError) as caught:  # the model alone never validates
        await model(client, "bundle.decide", {"kb": kb, "decisions": decisions})
    assert caught.value.code == ErrorCode.approval_required
    token = (await model(client, "view.token", {**asked, "scope": "bridge"}))["token"]
    act = {**asked, "action": "decide", "token": token}
    done = await model(client, "view.act", {**act, "args": {"decisions": decisions}})
    assert [r["decided"] for r in done["data"]["rows"]] == [None, "validated"]
    record = base_of(client, kb).records.get("bundle", sure["bundle_id"])
    assert (record["status"], record["status_by"]) == ("validated", "view")

    again = await client.call(
        "bundle.decide",
        {
            "kb": kb,
            "decisions": [
                *decisions,  # no longer proposed: dropped
                {"doc_id": unsure["bundle_id"], "action": "change", "value": "rejected"},
                {"doc_id": "NOPE", "action": "accept"},
            ],
        },
    )
    assert (again["written"], [(d["doc"], d["reason"]) for d in again["dropped"]]) == (
        1,
        [(sure["bundle_id"], "changed"), ("NOPE", "unknown_value")],
    )
    assert base_of(client, kb).records.get("bundle", unsure["bundle_id"])["status"] == "rejected"


async def test_a_bundle_the_user_saved_unvalidated_stays_to_decide(
    client: InProcessClient, kb: str
) -> None:
    saved = await client.call("bundle.upsert", {"kb": kb, **plan_bundle()})  # the user, proposed
    [row] = (await client.call("bundle.review", {"kb": kb}))["rows"]
    assert (row["doc_id"], row["decided"]) == (saved["bundle_id"], None)
    decisions = [{"doc_id": saved["bundle_id"], "action": "accept"}]
    done = await client.call("bundle.decide", {"kb": kb, "decisions": decisions})
    assert done["written"] == 1


async def test_a_confident_bundle_is_sure_from_the_policy_threshold(
    client: InProcessClient, kb: str
) -> None:
    confident = {**plan_bundle(), "confidence": 0.92}
    await model(client, "bundle.upsert", {"kb": kb, **confident})
    [row] = (await client.call("bundle.review", {"kb": kb}))["rows"]
    assert row["proposal"]["stage"] == "sure"  # 0.9 without a policy in force
