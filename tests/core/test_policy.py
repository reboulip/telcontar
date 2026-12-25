"""The approval policy: who approves it, what conforms, and what runs without a person."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from telcontar.core import machinepolicy, policy
from telcontar.core.client import InProcessClient
from telcontar.core.plans.model import PlanState, PlanStore
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.home import TctHome
from telcontar.core.profiles.loader import load_profile
from telcontar.core.profiles.model import label_text
from telcontar.core.userconfig import UserConfig, update_user_config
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


def approved_before_adr44(client: InProcessClient, kb: str) -> None:
    """A policy a person approved with 2.1: its naming has no language."""
    opened = base_of(client, kb)
    body = policy.PolicyBody.model_validate({**RULES, "naming": NAMING})
    made = policy.create(opened.layout, policy.Policy(**dict(body), version=9))
    policy.put_in_force(opened, made, actor="cli", via="user", at="2026-12-01T00:00:00Z")


NAMING = {"pattern": "{title}"}


async def rename_plan(
    client: InProcessClient, kb: str, new_name: str = "March invoice.txt", **title: Any
) -> dict[str, Any]:
    """The preview of a plan that renames the invoice, whose title a model read."""
    invoice = await doc_id(client, kb, "in/invoice-1.txt")
    field = {"value": "March invoice", "source": "excerpt", "confidence": 0.8, "producer": "m@1"}
    wire = {"kb": kb, "doc": invoice, "fields": {"title": {**field, **title}}}
    await client.call("doc.set_metadata", wire)
    ops = [{"op": "rename", "doc": invoice, "new_name": new_name}]
    return await preview(client, kb, await make_plan(client, kb, ops))


@pytest.mark.parametrize(
    ("source", "label"), [("human", "conforms"), ("excerpt", "below_threshold")]
)
async def test_a_policy_approved_before_adr44_does_not_get_wider(
    client: InProcessClient, kb: str, source: str, label: str
) -> None:
    approved_before_adr44(client, kb)
    shown = await rename_plan(client, kb, source=source, confidence=1.0)
    assert [c["conformance"] for c in shown["changes"]] == [label]


def test_the_digest_of_a_policy_approved_before_adr44_is_the_same() -> None:
    rules = {"structure": {"taxonomy_version": 1}, "naming": {"pattern": "{title}"}}
    found = policy.digest_of(policy.PolicyBody.model_validate(rules))
    assert found == "d448461a625b56053900ee031e3a89fd4a77ebbd8d7503b9ce81d2a57a24221e"


@pytest.mark.parametrize("mode", ["policy", "destructive_only", "always"])
async def test_renames_that_follow_the_approved_convention_run(
    client: InProcessClient, kb: str, mode: str
) -> None:
    await approved_policy(client, kb, {"naming": NAMING})
    client.engine.config = UserConfig.model_validate({"approval": {"mode": mode}})
    shown = await rename_plan(client, kb)
    assert shown["approval"]["required"] is (mode == "always")
    if mode == "always":
        return
    await apply_plan(client, kb, shown["plan_id"], shown["confirm_token"])
    assert (base_of(client, kb).root / "in/March invoice.txt").is_file()


@pytest.mark.parametrize("mode", ["policy", "destructive_only"])
@pytest.mark.parametrize(
    "change", [{"confidence": 0.79}, {"new_name": "Other.txt"}, {"value": ""}], ids=str
)
async def test_any_other_rename_is_never_applied_without_approval(
    client: InProcessClient, kb: str, mode: str, change: dict[str, Any]
) -> None:
    await approved_policy(client, kb, {"naming": NAMING})
    client.engine.config = UserConfig.model_validate({"approval": {"mode": mode}})
    shown = await rename_plan(client, kb, **change)
    assert shown["approval"]["required"] is True
    with pytest.raises(TctError) as caught:
        await apply_plan(client, kb, shown["plan_id"], shown["confirm_token"])
    assert caught.value.code == ErrorCode.approval_required


async def test_a_stricter_machine_policy_holds_the_renames(
    client: InProcessClient, kb: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    await approved_policy(client, kb, {"naming": NAMING})
    client.engine.config = UserConfig.model_validate({"approval": {"mode": "destructive_only"}})
    assert (await rename_plan(client, kb))["approval"]["required"] is False
    rules = machinepolicy.MachinePolicy({"approval.mode": "destructive_only"}, {}, "")
    monkeypatch.setattr(machinepolicy, "load", lambda: rules)
    assert (await rename_plan(client, kb))["approval"]["required"] is True


async def test_a_naming_alone_keeps_the_filing_rules_and_needs_no_taxonomy(
    client: InProcessClient, kb: str, tmp_path: Path
) -> None:
    await approved_policy(client, kb)
    await approved_policy(client, kb, {"naming": NAMING})
    found = policy.approved_policy(base_of(client, kb))
    assert found is not None and found.naming is not None
    assert (found.taxonomy_version, found.trash_criteria) == (1, RULES["trash_criteria"])

    put(tmp_path / "new", "in/invoice-1.txt", "one")
    other = await start(client, tmp_path / "new")
    await scan_result(client, other)
    wire = {"kb": other, "policy": {"naming": NAMING}, "rationale": "names"}
    waiting = await client.call("policy.propose", wire)
    await approved_policy(client, other, {"naming": {"pattern": "{date} {title}"}})
    assert (await client.call("kb.policy", {"kb": other}))["policy"]["structure"] is None
    await client.call("taxonomy.save", {"kb": other, "taxonomy": TAXONOMY})
    await client.call("taxonomy.save", {"kb": other, "status": "validated"})
    found = policy.approved_policy(base_of(client, other))
    assert found is not None and found.naming is not None  # the validation keeps the naming
    assert (found.taxonomy_version, found.naming.pattern) == (1, "{date} {title}")
    with pytest.raises(TctError) as caught:  # and an older proposal does not drop the filing rules
        wire = {"kb": other, "version": waiting["version"], "digest": waiting["digest"]}
        await client.call("policy.approve", wire)
    assert caught.value.data["reason"] == "filing_rules_in_force"


async def test_a_naming_alone_brings_no_rule_the_form_does_not_show(
    client: InProcessClient, kb: str
) -> None:
    hidden = {"trash_criteria": ["empty_file"], "control_sample": 0}
    await client.call("policy.revoke", {"kb": kb})
    for pattern in ("{title}", "{date} {title}"):  # with no policy in force, then with one
        await approved_policy(client, kb, {"naming": {"pattern": pattern}, **hidden})
        found = policy.approved_policy(base_of(client, kb))
        assert found is not None and found.trash_criteria == []
        assert found.control_sample > 0


async def test_the_type_is_written_with_its_label(client: InProcessClient, tmp_path: Path) -> None:
    put(tmp_path / "typed", "a.txt", "one")
    kb = await start(client, tmp_path / "typed", "is_it_project")
    await scan_result(client, kb)
    types = load_profile("is_it_project").doc.document_types
    item = next(t for t in types if label_text(t.label, "fr", t.id) != t.id)
    client.engine.config = UserConfig.model_validate({"language": "fr"})
    await approved_policy(client, kb, {"naming": {"pattern": "{type}"}})
    field = {"value": item.id, "source": "excerpt", "confidence": 0.9, "producer": "m@1"}
    wire = {"kb": kb, "doc": "a.txt", "fields": {"type": field}}
    await client.call("doc.set_metadata", wire)
    wanted = label_text(item.label, "fr", item.id)
    client.engine.config = UserConfig()  # the approved language stays
    ops = [{"op": "rename", "path": "a.txt", "new_name": f"{wanted}.txt"}]
    shown = await preview(client, kb, await make_plan(client, kb, ops))
    assert [c["conformance"] for c in shown["changes"]] == ["conforms"]
    checked = await client.call("kb.check", {"kb": kb})
    names = next(f for f in checked["findings"] if f["kind"] == "nonconforming_names")
    assert [i["expected"] for i in names["items"]] == [f"{wanted}.txt"]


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
