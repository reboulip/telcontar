"""The approval policy: who approves it, what conforms, and what runs without a person."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from telcontar.core import policy
from telcontar.core.client import InProcessClient
from telcontar.core.plans.model import PlanState, PlanStore
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.home import TctHome
from telcontar.core.userconfig import update_user_config
from tests.support.plans import apply_plan, approve, doc_id, make_plan, preview, stored
from tests.support.scan import base_of, open_client, put, scan_result, start

TAXONOMY = {"categories": [{"id": "bills", "name": "Bills", "match": {"names": ["invoice*"]}}]}
RULES = {
    "structure": {"taxonomy_version": 1},
    "trash_criteria": ["exact_duplicate_non_canonical", "temp_office_file"],
}
MODEL = "mcp:model"


@pytest.fixture
async def client(tct_home: Path) -> AsyncIterator[InProcessClient]:
    update_user_config(TctHome(tct_home), {"approval": {"mode": "policy"}})
    async with open_client(tct_home) as instance:
        yield instance


@pytest.fixture
async def kb(client: InProcessClient, tmp_path: Path) -> str:
    base = tmp_path / "base"
    put(base, "in/invoice-1.txt", "one")
    put(base, "in/letter.txt", "same text")
    put(base, "in/letter copy.txt", "same text")
    put(base, "in/~$draft.docx", "lock")
    kb_id = await start(client, base)
    await scan_result(client, kb_id)
    await client.call("taxonomy.save", {"kb": kb_id, "taxonomy": TAXONOMY})
    await client.call("taxonomy.save", {"kb": kb_id, "status": "validated"})
    return kb_id


async def approved_policy(client: InProcessClient, kb: str, rules: dict[str, Any] = RULES) -> None:
    made = await client.call("policy.propose", {"kb": kb, "policy": rules, "rationale": "tidy"})
    await client.call("policy.approve", {"kb": kb, "digest": made["digest"]})


async def run_plan(client: InProcessClient, kb: str) -> str:
    """The plan of a placement run: files the invoice."""
    job = await client.call("placement.suggest", {"kb": kb})
    await client.job_wait(job["job_id"])
    made = await client.call("placement.plan", {"kb": kb, "rationale": "bills"})
    return str(made["plan_id"])


async def test_only_a_person_puts_a_policy_in_force(client: InProcessClient, kb: str) -> None:
    wire = {"kb": kb, "policy": RULES, "rationale": "tidy"}
    made = await client.engine.call("policy.propose", wire, actor=MODEL)
    # v1 is the default policy the taxonomy validation put in force (ADR-40)
    assert (made["version"], made["status"], made["created"]) == (2, "proposed", True)
    assert not (await client.engine.call("policy.propose", wire, actor=MODEL))["created"]
    with pytest.raises(TctError) as caught:
        await client.engine.call(
            "policy.approve", {"kb": kb, "digest": made["digest"]}, actor=MODEL
        )
    assert caught.value.code == ErrorCode.approval_required
    with pytest.raises(TctError) as caught:
        await client.call("policy.approve", {"kb": kb, "digest": "0" * 64})
    assert caught.value.data["reason"] == "stale_digest"
    await client.call("policy.approve", {"kb": kb, "digest": made["digest"]})
    shown = await client.call("kb.policy", {"kb": kb})
    assert (shown["approved"], shown["mode"]) == (2, "policy")

    opened = base_of(client, kb)
    file = opened.layout.policy / "policy-v2.yaml"
    file.write_text(file.read_text("utf-8").replace("temp_office_file", "system_file"), "utf-8")
    assert policy.approved_policy(opened) is None  # edited since the approval
    assert (await client.engine.call("policy.revoke", {"kb": kb}, actor=MODEL))["revoked"] == [2]


async def test_a_draft_taxonomy_cannot_back_a_policy(client: InProcessClient, kb: str) -> None:
    body = {"categories": [{"id": "other", "name": "Other"}]}
    await client.call("taxonomy.save", {"kb": kb, "taxonomy": body})
    rules = {**RULES, "structure": {"taxonomy_version": 2}}
    with pytest.raises(TctError) as caught:
        await approved_policy(client, kb, rules)
    assert caught.value.data["reason"] == "taxonomy_draft"


async def test_a_conforming_plan_runs_without_a_person(client: InProcessClient, kb: str) -> None:
    await client.call("policy.revoke", {"kb": kb})  # the default one, from the validation
    plan_id = await run_plan(client, kb)
    shown = await preview(client, kb, plan_id)
    assert shown["approval"]["required"] and shown["policy"] is None
    await approved_policy(client, kb)
    shown = await preview(client, kb, plan_id)
    assert shown["approval"] == {"mode": "policy", "required": False, "decided": False}
    assert shown["policy"]["conforming"] and len(shown["policy"]["sample"]) == 3
    assert {c["conformance"] for c in shown["changes"]} == {"conforms"}
    job = await apply_plan(client, kb, plan_id, shown["confirm_token"])
    assert job["result"]["state"] == "applied"
    approval = stored(client, kb, plan_id).approval
    assert (approval["by"], approval["via"], approval["policy_version"]) == (
        "policy:v2",
        "policy",
        2,
    )


@pytest.mark.parametrize(
    ("ops", "label"),
    [
        ([{"op": "mkdir", "path": "Elsewhere"}], "deviation:structure"),
        (
            [{"op": "move", "path": "in/invoice-1.txt", "dest_dir": "Bills"}],
            "deviation:no_placement",
        ),
        (
            [{"op": "trash", "path": "in/invoice-1.txt", "reason": "temp_office_file"}],
            "deviation:criterion",
        ),
        (
            [{"op": "trash", "path": "in/invoice-1.txt", "reason": "because"}],
            "deviation:criterion",
        ),
        ([{"op": "trash", "path": "in/~$draft.docx", "reason": "temp_office_file"}], "conforms"),
        ([{"op": "write_file", "path": "run.bat", "content": "x"}], "deviation:op_not_covered"),
    ],
)
async def test_what_is_not_covered_waits_for_a_person(
    client: InProcessClient, kb: str, ops: list[dict[str, Any]], label: str
) -> None:
    await approved_policy(client, kb)
    plan_id = await make_plan(client, kb, ops)
    shown = await preview(client, kb, plan_id)
    assert [c["conformance"] for c in shown["changes"]] == [label]
    assert shown["approval"]["required"] is (label != "conforms")


async def test_an_extra_copy_conforms_only_while_one_copy_stays(
    client: InProcessClient, kb: str
) -> None:
    await approved_policy(client, kb)
    groups = (await client.call("kb.duplicates", {"kb": kb}))["groups"]
    keep, extra = groups[0]["canonical"]["doc_id"], groups[0]["copies"][0]["doc_id"]
    reason = "exact_duplicate_non_canonical"
    one = await make_plan(client, kb, [{"op": "trash", "doc": extra, "reason": reason}])
    assert (await preview(client, kb, one))["policy"]["conforming"]
    both = await make_plan(
        client,
        kb,
        [
            {"op": "trash", "doc": extra, "reason": reason},
            {"op": "trash", "doc": keep, "reason": reason},
        ],
    )
    shown = await preview(client, kb, both)
    assert shown["policy"]["deviations"] == 2 and shown["approval"]["required"]


async def test_a_models_placement_below_the_threshold_waits_for_a_person(
    client: InProcessClient, kb: str
) -> None:
    """ADR-40: uncalibrated, the model's placement conforms from the policy threshold (0.9)."""
    await approved_policy(client, kb)
    letter = await doc_id(client, kb, "in/letter.txt")
    record = {"category": "bills", "stage": "llm", "confidence": 0.85, "status": "proposed"}
    opened = base_of(client, kb)
    opened.records.upsert("placement", letter, record)
    plan_id = await make_plan(
        client, kb, [{"op": "set_category", "doc": letter, "category": "bills"}]
    )
    shown = await preview(client, kb, plan_id)
    assert shown["policy"]["below_threshold"] == 1
    assert [c["code"] for c in shown["checks"]] == ["below_threshold"]
    with pytest.raises(TctError) as caught:
        await client.call(
            "plan.apply", {"kb": kb, "plan_id": plan_id, "confirm_token": shown["confirm_token"]}
        )
    assert caught.value.code == ErrorCode.approval_required


async def test_an_applied_placement_keeps_the_evidence_that_backed_it(
    client: InProcessClient, kb: str
) -> None:
    letter = await doc_id(client, kb, "in/letter.txt")
    opened = base_of(client, kb)
    guess = {"category": "bills", "stage": "llm", "confidence": 0.99, "status": "applied"}
    opened.records.upsert("placement", letter, guess)
    await approved_policy(client, kb)
    plan_id = await run_plan(client, kb)  # moves the letter back to Bills
    shown = await preview(client, kb, plan_id)
    labels = {c["doc_id"]: c["conformance"] for c in shown["changes"] if c["op"] == "move"}
    # the model's 0.99 of the applied record backs the move (ADR-40: no calibration needed)
    assert labels[letter] == "conforms" and not shown["approval"]["required"]


async def test_a_newer_validated_taxonomy_files_under_its_policy_alone(
    client: InProcessClient, kb: str
) -> None:
    """Gate G4 R-07: v1 applied, v2 adds a rule and is validated, the policy covers v2."""
    plan_id = await run_plan(client, kb)
    await apply_plan(client, kb, plan_id, (await approve(client, kb, plan_id)))
    rule = [{"names": ["invoice*"]}, {"names": ["g4-facture*"]}]
    body = {"categories": [{"id": "bills", "name": "Bills", "match": rule}]}
    await client.call("taxonomy.save", {"kb": kb, "taxonomy": body})
    await client.call("taxonomy.save", {"kb": kb, "status": "validated"})
    await approved_policy(client, kb, {**RULES, "structure": {"taxonomy_version": 2}})
    put(base_of(client, kb).root, "inbox/g4-facture-1.txt", "Facture G4")
    await scan_result(client, kb)
    shown = await preview(client, kb, await run_plan(client, kb))
    assert shown["approval"]["required"] is False, shown["changes"]


async def test_the_approval_covers_the_taxonomy_it_was_given_for(
    client: InProcessClient, kb: str
) -> None:
    await approved_policy(client, kb)
    opened = base_of(client, kb)
    file = opened.layout.taxonomy / "taxonomy-v1.yaml"
    file.write_text(file.read_text("utf-8").replace("invoice*", "letter*"), "utf-8")
    assert policy.approved_policy(opened) is None


@pytest.mark.parametrize(
    ("source", "label"), [("human", "conforms"), ("excerpt", "below_threshold")]
)
async def test_a_rename_runs_alone_only_on_fields_no_model_wrote(
    client: InProcessClient, kb: str, source: str, label: str
) -> None:
    rules = {**RULES, "naming": {"pattern": "{title}"}}
    await approved_policy(client, kb, rules)
    invoice = await doc_id(client, kb, "in/invoice-1.txt")
    title = {"value": "March invoice", "source": source, "confidence": 1.0, "producer": "m@1"}
    wire = {"kb": kb, "doc": invoice, "fields": {"title": title}}
    await client.call("doc.set_metadata", wire)
    ops = [{"op": "rename", "doc": invoice, "new_name": "March invoice.txt"}]
    shown = await preview(client, kb, await make_plan(client, kb, ops))
    assert [c["conformance"] for c in shown["changes"]] == [label]


def _left_approved(client: InProcessClient, kb: str, plan_id: str, state: PlanState) -> None:
    """A plan the policy approved whose job did not run to the end (another job was running)."""
    store = PlanStore(base_of(client, kb).layout)
    plan = store.get(plan_id)
    plan.approval = {"by": "policy:v1", "via": "policy", "revision": plan.revision}
    plan.state = state
    store.save(plan)


async def test_a_policy_approval_does_not_outlive_the_policy(
    client: InProcessClient, kb: str
) -> None:
    await approved_policy(client, kb)
    plan_id = await run_plan(client, kb)
    token = (await preview(client, kb, plan_id))["confirm_token"]
    _left_approved(client, kb, plan_id, PlanState.approved)
    await client.call("policy.revoke", {"kb": kb})
    wire = {"kb": kb, "plan_id": plan_id, "confirm_token": token}
    with pytest.raises(TctError) as caught:
        await client.engine.call("plan.apply", wire, actor=MODEL)
    assert caught.value.code == ErrorCode.approval_required
    _left_approved(client, kb, plan_id, PlanState.failed)
    with pytest.raises(TctError) as caught:
        await client.engine.call("plan.apply", wire, actor=MODEL)
    assert caught.value.data and caught.value.data["reason"] == "policy_approval_spent"


async def test_a_copy_is_not_trashed_alone_when_the_kept_one_changed(
    client: InProcessClient, kb: str
) -> None:
    await approved_policy(client, kb)
    base = base_of(client, kb).root
    copy = await doc_id(client, kb, "in/letter copy.txt")
    ops = [{"op": "trash", "doc": copy, "reason": "exact_duplicate_non_canonical"}]
    plan_id = await make_plan(client, kb, ops)
    assert (await preview(client, kb, plan_id))["changes"][0]["conformance"] == "conforms"
    (base / "in/letter.txt").write_text("edited since the scan", "utf-8")
    shown = await preview(client, kb, plan_id)
    assert shown["changes"][0]["conformance"] == "deviation:criterion"


async def test_only_the_user_lifts_their_rejection(client: InProcessClient, kb: str) -> None:
    await approved_policy(client, kb)
    plan_id = await run_plan(client, kb)
    shown = await preview(client, kb, plan_id)
    wire = {"kb": kb, "plan_id": plan_id}
    await client.call("plan.reject", {**wire, "revision": shown["revision"]})
    await client.engine.call(
        "plan.add_ops", {**wire, "ops": [{"op": "mkdir", "path": "Extra"}]}, actor=MODEL
    )
    shown = await preview(client, kb, plan_id)
    with pytest.raises(TctError) as caught:
        await client.engine.call(
            "plan.apply", {**wire, "confirm_token": shown["confirm_token"]}, actor=MODEL
        )
    assert caught.value.data and caught.value.data["reason"] == "rejected"
    await client.call("plan.approve", {**wire, "confirm_token": shown["confirm_token"]})
    assert not (await preview(client, kb, plan_id))["rejected"]
