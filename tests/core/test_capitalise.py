from pathlib import Path
from typing import Any

import pytest

from telcontar.core import placements
from telcontar.core.client import InProcessClient
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.userconfig import UserConfig
from tests.support.scan import base_of, open_client, put, scan_result, start


@pytest.fixture
async def client(tct_home: Path):
    async with open_client(tct_home) as instance:
        yield instance


@pytest.fixture
async def kb(client: InProcessClient, tmp_path: Path) -> str:
    base = tmp_path / "base"
    for name in ("charter", "old draft", "copy note", "minutes"):
        put(base, f"work/{name}.txt", f"the {name} of the project")
    kb_id = await start(client, base)
    await scan_result(client, kb_id)
    return kb_id


async def docs(client: InProcessClient, kb: str) -> dict[str, dict[str, Any]]:
    page = await client.call("capitalise.page", {"kb": kb})
    return {row["path"].split("/")[-1].removesuffix(".txt"): row for row in page["rows"]}


def value(name: str, number: float) -> dict[str, Any]:
    return {"doc": f"work/{name}.txt", "value": number, "justification": "because"}


def accepted(row: dict[str, Any]) -> dict[str, Any]:
    """ "Accept" carries what the user saw."""
    shown = row["proposal"]["disposition"]
    return {"doc_id": row["doc_id"], "action": "accept", "value": shown}


def a_decision(client: InProcessClient, kb: str, content_id: str) -> None:
    base_of(client, kb).records.upsert(
        "ku",
        "K1",
        {"type": "decision", "statement": "keep", "provenance": {"fragment": f"{content_id}#0"}},
    )


async def test_values_become_dispositions_and_a_holder_is_never_trash(
    client: InProcessClient, kb: str
) -> None:
    before = await docs(client, kb)
    content = base_of(client, kb).records.get("doc", before["minutes"]["doc_id"])["content_id"]
    a_decision(client, kb, content)
    items = [value("charter", 0.9), value("old draft", 0.3), value("copy note", 0.05)]
    saved = await client.call("capitalise.set", {"kb": kb, "items": [*items, value("minutes", 0)]})
    assert (saved["written"], saved["guarded"]) == (4, 1)
    after = await docs(client, kb)
    assert {n: r["proposal"]["disposition"] for n, r in after.items()} == {
        "charter": "reference",
        "old draft": "contextual",
        "copy note": "no_value",
        "minutes": "contextual",
    }
    assert after["minutes"]["features"]["in_force_decisions"] == 1
    assert after["minutes"]["proposal"]["guard"] == "in_force_decision"


async def test_only_the_users_choices_make_the_plan(client: InProcessClient, kb: str) -> None:
    items = [value("charter", 0.9), value("old draft", 0.3), value("copy note", 0.05)]
    await client.call("capitalise.set", {"kb": kb, "items": items})
    wire = {"kb": kb, "rationale": "tidy"}
    with pytest.raises(TctError) as caught:  # nothing is validated yet
        await client.call("capitalise.plan", wire)
    assert caught.value.data and caught.value.data["reason"] == "nothing_to_do"
    rows = await docs(client, kb)
    decisions = [accepted(r) for r in rows.values() if r["proposal"]]
    with pytest.raises(TctError) as caught:
        await client.engine.call(
            "capitalise.decide", {"kb": kb, "decisions": decisions}, actor="mcp:test"
        )
    assert caught.value.code == ErrorCode.approval_required
    await client.call("capitalise.decide", {"kb": kb, "decisions": decisions})
    refused = await client.engine.call(
        "capitalise.set", {"kb": kb, "items": [value("charter", 0)]}, actor="mcp:test"
    )
    assert refused["dropped"][0]["reason"] == "confirmed"

    made = await client.call("capitalise.plan", wire)
    shown = await client.call("plan.preview", {"kb": kb, "plan_id": made["plan_id"]})
    apply = {"kb": kb, "plan_id": made["plan_id"], "confirm_token": shown["confirm_token"]}
    await client.call("plan.approve", apply)
    job = await client.call("plan.apply", apply)
    await client.job_wait(job["job_id"])
    root = base_of(client, kb).root
    assert (root / "_archive/work/old draft.txt").is_file()
    assert not (root / "work/copy note.txt").exists()
    assert (root / "work/charter.txt").is_file()
    await scan_result(client, kb)
    assert set(await docs(client, kb)) == {"charter", "minutes"}  # archived: left alone
    filed = placements.filed_paths(base_of(client, kb)).values()
    assert filed and not [p for p in filed if p.startswith("_archive/")]  # ventilation too


async def test_a_choice_about_a_text_that_changed_is_not_applied(
    client: InProcessClient, kb: str
) -> None:
    await client.call("capitalise.set", {"kb": kb, "items": [value("copy note", 0.05)]})
    rows = await docs(client, kb)
    decisions = [accepted(rows["copy note"])]
    await client.call("capitalise.decide", {"kb": kb, "decisions": decisions})
    (base_of(client, kb).root / "work/copy note.txt").write_text("rewritten since", "utf-8")
    await scan_result(client, kb)
    assert (await docs(client, kb))["copy note"]["proposal"] is None
    with pytest.raises(TctError) as caught:
        await client.call("capitalise.plan", {"kb": kb, "rationale": "tidy"})
    assert caught.value.data and caught.value.data["reason"] == "nothing_to_do"


async def test_accept_never_records_a_proposal_the_user_did_not_see(
    client: InProcessClient, kb: str
) -> None:
    await client.call("capitalise.set", {"kb": kb, "items": [value("charter", 0.9)]})
    seen = accepted((await docs(client, kb))["charter"])
    await client.call("capitalise.set", {"kb": kb, "items": [value("charter", 0.0)]})
    for decision in (seen, {"doc_id": seen["doc_id"], "action": "change"}):
        result = await client.call("capitalise.decide", {"kb": kb, "decisions": [decision]})
        assert result["written"] == 0 and len(result["dropped"]) == 1
    with pytest.raises(TctError):
        await client.call("capitalise.plan", {"kb": kb, "rationale": "tidy"})


async def test_a_holder_stays_out_of_the_trash_even_edited_or_chosen_by_the_user(
    client: InProcessClient, kb: str
) -> None:
    before = await docs(client, kb)
    content = base_of(client, kb).records.get("doc", before["minutes"]["doc_id"])["content_id"]
    a_decision(client, kb, content)
    (base_of(client, kb).root / "work/minutes.txt").write_text("a typo fixed", "utf-8")
    await scan_result(client, kb)
    assert (await docs(client, kb))["minutes"]["features"]["in_force_decisions"] == 1
    await client.call("capitalise.set", {"kb": kb, "items": [value("minutes", 0.3)]})
    chosen = {"doc_id": before["minutes"]["doc_id"], "action": "change", "value": "no_value"}
    await client.call("capitalise.decide", {"kb": kb, "decisions": [chosen]})
    with pytest.raises(TctError) as caught:
        await client.call("capitalise.plan", {"kb": kb, "rationale": "tidy"})
    assert caught.value.data and caught.value.data["reason"] == "nothing_to_do"


async def test_local_only_mode_keeps_the_reasons_from_a_model(
    client: InProcessClient, kb: str
) -> None:
    await client.call("capitalise.set", {"kb": kb, "items": [value("charter", 0.9)]})
    client.engine.config = UserConfig.model_validate({"egress": {"mode": "local_only"}})
    for method in ("capitalise.page", "capitalise.review"):
        shown = await client.engine.call(method, {"kb": kb}, actor="mcp:test")
        assert "because" not in str(shown)
