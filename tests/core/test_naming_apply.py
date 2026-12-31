"""``naming.apply`` and the examples of ``policy.propose``: rename by the approved convention."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from telcontar.core.client import InProcessClient
from telcontar.core.commands import naming, plan_apply
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.naming import field_values
from telcontar.core.userconfig import UserConfig
from tests.core.test_policy import approved_before_adr44, approved_policy, client, kb
from tests.support.plans import doc_id
from tests.support.scan import base_of, scan_result

__all__ = ["client", "kb"]

RULE = {"naming": {"pattern": "{title}"}}


async def titled(client: InProcessClient, kb: str, path: str, title: str, **field: Any) -> None:
    value = {"value": title, "source": "excerpt", "confidence": 0.9, "producer": "m@1", **field}
    doc = await doc_id(client, kb, path)
    await client.call("doc.set_metadata", {"kb": kb, "doc": doc, "fields": {"title": value}})


async def renamed(client: InProcessClient, kb: str) -> dict[str, Any]:
    result: dict[str, Any] = await client.call("naming.apply", {"kb": kb})
    if result["job_id"]:
        assert (await client.job_wait(result["job_id"]))["state"] == "succeeded"
    return result


def names(client: InProcessClient, kb: str) -> set[str]:
    return {p.name for p in (Path(base_of(client, kb).root) / "in").iterdir()}


async def test_the_sure_names_change_at_once_and_only_once(
    client: InProcessClient, kb: str
) -> None:
    await titled(client, kb, "in/invoice-1.txt", "March invoice")
    await titled(client, kb, "in/letter.txt", "A letter", confidence=0.7)
    before = names(client, kb)
    made = await client.call("policy.propose", {"kb": kb, "policy": RULE, "rationale": "names"})
    assert made["examples"] == [
        {"path": "in/invoice-1.txt", "name": "March invoice.txt", "confidence": 0.9}
    ]
    assert (made["to_rename"], names(client, kb)) == (1, before)  # a proposal changes nothing
    await client.call("policy.approve", {"kb": kb, "digest": made["digest"]})

    result = await renamed(client, kb)
    assert (result["renames"], result["approval_required"]) == (1, False)
    assert result["left_aside"] == made["left_aside"] and result["left_aside"]["not_sure"] >= 1
    assert result["least_sure"][0]["name"] == "March invoice.txt"
    assert names(client, kb) == before - {"invoice-1.txt"} | {"March invoice.txt"}

    await scan_result(client, kb)  # the new name is read as a clue too: it must not win
    again = await renamed(client, kb)
    assert (again["renames"], again["plan_id"]) == (0, None)
    undone = await client.call("plan.undo", {"kb": kb, "plan_id": result["plan_id"]})
    assert undone and names(client, kb) == before


async def test_the_policy_view_shows_examples_and_approving_there_renames(
    client: InProcessClient, kb: str
) -> None:
    await titled(client, kb, "in/invoice-1.txt", "March invoice")
    made = await client.call("policy.propose", {"kb": kb, "policy": RULE, "rationale": "names"})
    asked = {"kb": kb, "view": "policy", "id": str(made["version"])}
    offered = (await client.engine.call("view.load", asked, actor="app"))["data"]
    assert offered["to_rename"] == 1 and offered["examples"][0]["name"] == "March invoice.txt"
    act = {**asked, "action": "rename", "args": {"digest": offered["digest"]}}
    done = await client.engine.call("view.act", act, actor="app")
    assert done["data"]["approved"] == made["version"] and done["then"]["renames"] == 1
    assert (await client.job_wait(done["then"]["job_id"]))["state"] == "succeeded"
    assert "March invoice.txt" in names(client, kb)


async def test_two_documents_with_one_name_keep_both(client: InProcessClient, kb: str) -> None:
    await titled(client, kb, "in/invoice-1.txt", "Same")
    await titled(client, kb, "in/letter.txt", "Same")
    await approved_policy(client, kb, RULE)
    result = await renamed(client, kb)
    assert {"Same.txt", "Same (2).txt"} <= names(client, kb)
    assert result["renames"] >= 2
    assert (await renamed(client, kb))["renames"] == 0  # "Same (2)" is not renamed for ever


async def test_the_plan_waits_when_every_plan_needs_the_user(
    client: InProcessClient, kb: str
) -> None:
    await titled(client, kb, "in/invoice-1.txt", "March invoice")
    await approved_policy(client, kb, RULE)
    before = names(client, kb)
    client.engine.config = UserConfig.model_validate({"approval": {"mode": "always"}})
    result = await renamed(client, kb)
    assert result["approval_required"] and result["job_id"] is None and result["plan_id"]
    assert names(client, kb) == before


async def test_an_older_approval_leaves_aside_what_a_model_read(
    client: InProcessClient, kb: str
) -> None:
    await titled(client, kb, "in/invoice-1.txt", "March invoice")
    approved_before_adr44(client, kb)
    result = await renamed(client, kb)
    assert result["renames"] == 0 and result["left_aside"]["not_sure"] >= 1


async def test_a_plan_has_a_size_and_the_rest_comes_next(
    client: InProcessClient, kb: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    await titled(client, kb, "in/invoice-1.txt", "One")
    await titled(client, kb, "in/~$draft.docx", "Two")
    await titled(client, kb, "in/letter.txt", "Three")
    await approved_policy(client, kb, RULE)
    monkeypatch.setattr(naming, "MAX_OPS_PER_PLAN", 1)
    result = await renamed(client, kb)
    assert result["renames"] == 1 and result["remaining"] >= 1


async def test_without_a_convention_it_says_so(client: InProcessClient, kb: str) -> None:
    with pytest.raises(TctError) as caught:
        await client.call("naming.apply", {"kb": kb})
    assert caught.value.data["reason"] == "no_naming_convention"


async def test_the_new_names_stay_here_when_the_text_does(client: InProcessClient, kb: str) -> None:
    await titled(client, kb, "in/invoice-1.txt", "March invoice")
    client.engine.config = UserConfig.model_validate({"egress": {"mode": "local_only"}})
    wire = {"kb": kb, "policy": RULE, "rationale": "names"}
    made = await client.engine.call("policy.propose", wire, actor="mcp:cloud")
    assert made["to_rename"] == 1 and "March" not in str(made)


async def test_a_new_pattern_keeps_the_confidence_the_user_approved(
    client: InProcessClient, kb: str
) -> None:
    await titled(client, kb, "in/invoice-1.txt", "March invoice")  # 0.9
    strict = {"rename_min_confidence": 0.95}
    await approved_policy(client, kb, {**RULE, "thresholds": strict})
    wire = {"kb": kb, "policy": {"naming": {"pattern": "A {title}"}}, "rationale": "names"}
    made = await client.call("policy.propose", wire)
    assert (made["rename_min_confidence"], made["to_rename"]) == (0.95, 0)


async def test_a_busy_base_keeps_the_plan_and_says_where_it_waits(
    client: InProcessClient, kb: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    await titled(client, kb, "in/invoice-1.txt", "March invoice")
    await approved_policy(client, kb, RULE)

    def busy(*_: Any) -> None:
        raise TctError(ErrorCode.job_running, "a scan job is running")

    monkeypatch.setattr(plan_apply, "plan_apply", busy)
    result = await client.call("naming.apply", {"kb": kb})
    assert result["approval_required"] and result["plan_id"] and result["job_id"] is None


def test_several_authors_make_a_readable_name() -> None:
    rows = {"author": {"value_json": '["Ann", "Bob"]'}, "title": {"value_json": '"Report"'}}
    assert field_values("{author} {title}", rows, {}) == {"author": "Ann, Bob", "title": "Report"}


async def test_the_survey_counts_what_apply_renames(client: InProcessClient, kb: str) -> None:
    await titled(client, kb, "in/invoice-1.txt", "March invoice")
    assert await client.call("naming.survey", {"kb": kb}) == {"to_rename": 0, "left_aside": {}}
    await approved_policy(client, kb, RULE)
    found = await client.call("naming.survey", {"kb": kb})
    result = await renamed(client, kb)
    assert found == {"to_rename": 1, "left_aside": result["left_aside"]}
    assert (await client.call("naming.survey", {"kb": kb}))["to_rename"] == 0
