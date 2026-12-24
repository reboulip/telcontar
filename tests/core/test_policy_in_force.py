"""ADR-40: validating a taxonomy puts a policy in force in the same gesture; a model's placement at
or above the policy threshold conforms without calibration; in ``policy`` mode a placement plan
holds the sure filings and leaves the unsure ones to a person."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from telcontar.core import calibration
from telcontar.core.client import InProcessClient
from telcontar.core.errors import TctError
from telcontar.core.userconfig import UserConfig
from tests.support.plans import apply_plan, approve, doc_id, preview
from tests.support.scan import base_of, open_client, put, scan_result, start

TAXONOMY = {"categories": [{"id": "bills", "name": "Bills", "match": {"names": ["invoice*"]}}]}


@pytest.fixture
async def client(tct_home: Path) -> AsyncIterator[InProcessClient]:
    async with open_client(tct_home) as instance:  # the default mode: policy
        yield instance


@pytest.fixture
async def kb(client: InProcessClient, tmp_path: Path) -> str:
    base = tmp_path / "base"
    put(base, "in/invoice-1.txt", "one")
    put(base, "in/letter.txt", "a letter")
    put(base, "in/receipt.txt", "a receipt")
    kb_id = await start(client, base)
    await scan_result(client, kb_id)
    await client.call("taxonomy.save", {"kb": kb_id, "taxonomy": TAXONOMY})
    return kb_id


async def validate(client: InProcessClient, kb: str) -> int | None:
    saved = await client.call("taxonomy.save", {"kb": kb, "status": "validated"})
    return saved["policy"]


async def test_validating_puts_the_default_policy_in_force(
    client: InProcessClient, kb: str
) -> None:
    assert await validate(client, kb) == 1
    shown = await client.call("kb.policy", {"kb": kb})
    assert (shown["approved"], shown["mode"]) == (1, "policy")
    rules = shown["policy"]
    assert rules["structure"] == {"taxonomy_version": 1}
    assert (rules["trash_criteria"], rules["quarantine_criteria"]) == ([], ["failed_extraction"])
    assert rules["thresholds"]["placement_min_confidence"] == 0.9
    assert rules["control_sample"] == 0.1
    log = await client.call("kb.log", {"kb": kb, "kinds": ["policy.approved"]})
    assert log["events"][0]["data"]["via"] == "user"


async def test_a_new_taxonomy_version_carries_the_policy_in_force_over(
    client: InProcessClient, kb: str
) -> None:
    await validate(client, kb)
    rules = {"structure": {"taxonomy_version": 1}, "thresholds": {"placement_min_confidence": 0.95}}
    made = await client.call("policy.propose", {"kb": kb, "policy": rules, "rationale": "stricter"})
    await client.call("policy.approve", {"kb": kb, "digest": made["digest"]})
    changed = {"categories": [{**TAXONOMY["categories"][0], "name": "Invoices"}]}
    await client.call("taxonomy.save", {"kb": kb, "taxonomy": changed})
    assert await validate(client, kb) == 3
    shown = await client.call("kb.policy", {"kb": kb})
    assert shown["policy"]["structure"] == {"taxonomy_version": 2}
    assert shown["policy"]["thresholds"]["placement_min_confidence"] == 0.95
    assert {v["version"]: v["status"] for v in shown["versions"]} == {
        1: "superseded",
        2: "superseded",
        3: "approved",
    }


async def test_a_revoked_policy_stays_revoked_after_a_validation(
    client: InProcessClient, kb: str
) -> None:
    await validate(client, kb)
    await client.call("policy.revoke", {"kb": kb})
    changed = {"categories": [{**TAXONOMY["categories"][0], "name": "Invoices"}]}
    await client.call("taxonomy.save", {"kb": kb, "taxonomy": changed})
    assert await validate(client, kb) is None
    assert (await client.call("kb.policy", {"kb": kb}))["approved"] is None


async def placed_by_the_model(client: InProcessClient, kb: str, **sure: float) -> str:
    """A placement run: the rules file the invoice, the model files the others."""
    job = await client.call("placement.suggest", {"kb": kb})
    run_id = (await client.job_wait(job["job_id"]))["result"]["run_id"]
    items = [
        {"doc": await doc_id(client, kb, f"in/{name}.txt"), "category": "bills", "confidence": c}
        for name, c in sure.items()
    ]
    wire = {"kb": kb, "placements": items, "run_id": run_id, "model": "m"}
    await client.engine.call("placement.set", wire, actor="mcp:test")
    return str(run_id)


async def test_a_placement_plan_holds_the_sure_filings_only(
    client: InProcessClient, kb: str
) -> None:
    await validate(client, kb)
    run_id = await placed_by_the_model(client, kb, letter=0.7, receipt=0.95)
    made = await client.call("placement.plan", {"kb": kb, "run_id": run_id, "rationale": "file"})
    assert made["unsure"] == 1
    review = await client.call("review.get", {"kb": kb, "batch_id": run_id})
    sure = {row["path"]: row["sure"] for row in review["rows"]}
    assert (sure["in/letter.txt"], sure["in/receipt.txt"]) == (False, True)  # as the plan does
    assert review["rows"][0]["path"] == "in/letter.txt"  # what waits comes first
    shown = await preview(client, kb, made["plan_id"])
    moved = {c["from"] for c in shown["changes"] if c["op"] == "move"}
    assert moved == {"in/invoice-1.txt", "in/receipt.txt"}  # the model's 0.95, no calibration
    assert shown["approval"]["required"] is False
    assert shown["policy"]["sample"]  # the control sample still lists operations to check


async def test_only_unsure_filings_make_no_plan(client: InProcessClient, kb: str) -> None:
    await validate(client, kb)
    run_id = await placed_by_the_model(client, kb, letter=0.7)
    first = await client.call("placement.plan", {"kb": kb, "run_id": run_id, "rationale": "file"})
    job = await client.call(
        "plan.apply",
        {
            "kb": kb,
            "plan_id": first["plan_id"],
            "confirm_token": (await preview(client, kb, first["plan_id"]))["confirm_token"],
        },
    )
    await client.job_wait(job["job_id"])
    with pytest.raises(TctError) as caught:
        await client.call("placement.plan", {"kb": kb, "run_id": run_id, "rationale": "again"})
    assert caught.value.data == {"reason": "nothing_to_do", "unsure": 1}


async def test_a_filing_already_applied_is_not_counted_unsure(
    client: InProcessClient, kb: str
) -> None:
    await validate(client, kb)
    run_id = await placed_by_the_model(client, kb, letter=0.7)
    engine = client.engine
    engine.config = UserConfig.model_validate({"approval": {"mode": "always"}})  # a 1.x-era base
    made = await client.call("placement.plan", {"kb": kb, "run_id": run_id, "rationale": "file"})
    token = await approve(client, kb, made["plan_id"])  # the user filed the unsure letter too
    assert (await apply_plan(client, kb, made["plan_id"], token))["state"] == "succeeded"
    engine.config = UserConfig()  # back to the default, policy
    with pytest.raises(TctError) as caught:
        await client.call("placement.plan", {"kb": kb, "run_id": run_id, "rationale": "again"})
    assert caught.value.data == {"reason": "nothing_to_do"}  # nothing left waits for the user


async def test_a_stage_measured_imprecise_never_conforms(client: InProcessClient, kb: str) -> None:
    await validate(client, kb)
    opened = base_of(client, kb)
    assert calibration.floor(opened, 1, "llm") == 0.0
    calibration.save(opened, 1, {"thresholds": {}, "decisions": {"llm": 25}})
    assert calibration.floor(opened, 1, "llm") is None
    run_id = await placed_by_the_model(client, kb, receipt=0.99)
    made = await client.call("placement.plan", {"kb": kb, "run_id": run_id, "rationale": "file"})
    shown = await preview(client, kb, made["plan_id"])
    assert {c["from"] for c in shown["changes"] if c["op"] == "move"} == {"in/invoice-1.txt"}


@pytest.mark.parametrize("mode", ["never", "destructive_only"])
async def test_the_note_names_the_mode_when_no_policy_is_in_force(
    client: InProcessClient, kb: str, mode: str
) -> None:
    client.engine.config = UserConfig.model_validate({"approval": {"mode": mode}})
    shown = await client.call("kb.policy", {"kb": kb})  # no taxonomy validated: no policy
    assert shown["mode"] == mode and shown["approved"] is None
    assert mode in shown["note"] and "waits for a person" not in shown["note"]
