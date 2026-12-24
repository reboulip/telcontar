"""Stages 3 to 5: the local classifier, the model's worklist, the user's answers, calibration."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from telcontar.core import calibration
from telcontar.core.analysis import stages
from telcontar.core.client import InProcessClient
from telcontar.core.context import EMBEDDED_JOB_CLIENT
from telcontar.core.commands import placement as placement_commands
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.userconfig import UserConfig
from tests.core.test_analyze_job import next_batch, prepare, route_locally
from tests.support.plans import doc_id
from tests.support.scan import base_of, open_client, put, scan_result, start

BODY = {
    "categories": [
        {"id": "admin", "name": "Admin"},
        {"id": "bills", "name": "Bills", "parent": "admin", "match": {"names": ["invoice*"]}},
        {"id": "travel", "name": "Travel"},
    ]
}
MODEL = "mcp:model"
WORDS = "Ticket for the train to the conference, seat and platform. " * 8


class Classifier:
    """Says ``pick`` when it is offered, else the first label."""

    def __init__(self, pick: str, sure: float = 5.0) -> None:
        self.pick, self.sure = pick, sure

    def classify(self, text: str, task: str, labels: list[str], budget: int = 512) -> list[float]:
        return [self.sure if label == self.pick else 0.0 for label in labels]


@pytest.fixture
async def client(tct_home: Path) -> AsyncIterator[InProcessClient]:
    async with open_client(tct_home) as instance:
        yield instance


@pytest.fixture
async def kb(client: InProcessClient, tmp_path: Path) -> str:
    base = tmp_path / "base"
    put(base, "in/invoice-1.txt", "one " + WORDS)
    put(base, "in/zzz.txt", WORDS)
    kb_id = await start(client, base)
    await scan_result(client, kb_id)
    await client.call("taxonomy.save", {"kb": kb_id, "taxonomy": BODY})
    await client.call("taxonomy.save", {"kb": kb_id, "status": "validated"})
    return kb_id


async def job(client: InProcessClient, method: str, wire: dict[str, Any]) -> dict[str, Any]:
    started = await client.call(method, wire)
    status = await client.job_wait(started["job_id"])
    assert status["state"] == "succeeded", status["error"]
    return dict(status["result"])


async def rows(client: InProcessClient, kb: str, run_id: str) -> dict[str, dict[str, Any]]:
    page = await client.call("placement.page", {"kb": kb, "run_id": run_id})
    return {row["path"]: row for row in page["rows"]}


def test_a_path_is_the_product_of_its_levels(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    route_locally(monkeypatch, "classify")
    monkeypatch.setattr(stages, "CLASSIFIER_FACTORY", lambda home, key: Classifier("Admin"))
    local = stages.LocalStages(None, UserConfig())  # type: ignore[arg-type]
    tree = [("admin", "Admin", None), ("bills", "Bills", "admin"), ("travel", "Travel", None)]
    found = local.category_path("text", tree)
    assert found and found[0] == "bills" and 0.95 < found[1] < 1  # an only child keeps it all


async def test_the_classifier_takes_only_what_rules_left_and_waits_for_calibration(
    client: InProcessClient, kb: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    route_locally(monkeypatch, "classify")
    monkeypatch.setattr(stages, "CLASSIFIER_FACTORY", lambda home, key: Classifier("Travel"))
    done = await job(client, "placement.suggest", {"kb": kb})
    assert done["counts"]["rules"] == 1 and done["counts"]["classifier"] == 1
    assert done["counts"]["classify_tokens"] > 0
    found = await rows(client, kb, done["run_id"])
    assert (found["in/zzz.txt"]["category"], found["in/zzz.txt"]["stage"]) == (
        "travel",
        "classifier",
    )
    assert calibration.floor(base_of(client, kb), 1, "classifier") is None
    assert calibration.floor(base_of(client, kb), 1, "rules") == 0.9


async def test_a_model_places_the_residue_from_a_worklist(client: InProcessClient, kb: str) -> None:
    done = await job(client, "placement.suggest", {"kb": kb})
    run = done["run_id"]
    selection = {"placement_run": run}
    result = await prepare(client, kb, selection=selection)
    assert result["items"] == 1 and result["schema_ref"] == "tct://kb/taxonomy"
    batch = await next_batch(client, kb, result["worklist_id"])
    item = batch["items"][0]
    assert item["fields"] == ["category"] and batch["schema_ref"] == "tct://kb/taxonomy"
    answer = {"doc": item["doc_id"], "category": "travel", "confidence": 0.99}
    wire = {"kb": kb, "run_id": run, "placements": [answer], "model": "m-1"}
    assert (await client.engine.call("placement.set", wire, actor=MODEL))["written"] == 1
    row = (await rows(client, kb, run))["in/zzz.txt"]
    assert (row["stage"], row["decided"]) == ("llm", True)
    assert not (await next_batch(client, kb, result["worklist_id"]))["items"]
    ledger = base_of(client, kb).state.query(
        "SELECT operation FROM ledger WHERE operation = 'ventilate.llm'"
    )
    assert len(ledger) == 1
    again = await job(client, "placement.suggest", {"kb": kb})  # the answer is not lost
    assert (await rows(client, kb, again["run_id"]))["in/zzz.txt"]["stage"] == "llm"


async def test_each_copy_left_undecided_is_an_item_of_its_own(
    client: InProcessClient, kb: str, tmp_path: Path
) -> None:
    put(tmp_path / "base", "in/copy.txt", WORDS)  # the same bytes as in/zzz.txt
    await scan_result(client, kb)
    done = await job(client, "placement.suggest", {"kb": kb})
    result = await prepare(client, kb, selection={"placement_run": done["run_id"]})
    batch = await next_batch(client, kb, result["worklist_id"])
    placed = {item["doc_id"] for item in batch["items"]}
    assert placed == {await doc_id(client, kb, p) for p in ("in/zzz.txt", "in/copy.txt")}
    assert "duplicate" not in result["counts"]


async def test_the_model_relays_the_users_choice_from_the_chat(
    client: InProcessClient, kb: str
) -> None:
    await job(client, "placement.suggest", {"kb": kb})
    letter = await doc_id(client, kb, "in/zzz.txt")
    wire = {"kb": kb, "placements": [{"doc": letter, "category": "travel"}], "source": "human"}
    await client.engine.call("placement.set", wire, actor=MODEL)  # Gate G4 (AL10): no form
    stored = base_of(client, kb).records.get("placement", letter) or {}
    assert (stored["stage"], stored["status"], stored["producer"]) == ("human", "validated", "chat")


async def test_only_a_person_validates_and_the_validated_choice_wins(
    client: InProcessClient, kb: str
) -> None:
    run = (await job(client, "placement.suggest", {"kb": kb}))["run_id"]
    letter = await doc_id(client, kb, "in/zzz.txt")
    choice = {"doc": letter, "category": "travel"}
    wire = {"kb": kb, "placements": [choice], "source": "human"}
    with pytest.raises(TctError) as caught:  # a headless run has no user to relay
        await client.engine.call("placement.set", wire, actor=f"mcp:{EMBEDDED_JOB_CLIENT}")
    assert caught.value.code == ErrorCode.approval_required

    batch = await client.call("review.get", {"kb": kb, "batch_id": run})
    assert [(r["path"], r["sure"]) for r in batch["rows"]] == [
        ("in/zzz.txt", False), ("in/invoice-1.txt", True),
    ]  # fmt: skip
    decisions = [{"doc_id": letter, "action": "change", "value": "travel"}]
    decide = {"kb": kb, "batch_id": run, "decisions": decisions}
    with pytest.raises(TctError):
        await client.engine.call("review.decide", decide, actor=MODEL)
    assert (await client.call("review.decide", decide))["written"] == 1
    late = {**choice, "category": "admin", "confidence": 1.0}
    dropped = await client.engine.call(
        "placement.set", {"kb": kb, "run_id": run, "placements": [late]}, actor=MODEL
    )
    assert dropped["dropped"][0]["reason"] == "confirmed"
    assert (await rows(client, kb, run))["in/zzz.txt"]["category"] is None  # nothing rewritten

    made = await client.call("placement.plan", {"kb": kb, "run_id": run, "rationale": "sort"})
    shown = await client.call("plan.preview", {"kb": kb, "plan_id": made["plan_id"]})
    assert "Travel/zzz.txt" in [c["to"] for c in shown["changes"]]


def test_a_threshold_needs_enough_right_decisions() -> None:
    right = [(0.8, True)] * 25
    assert calibration.threshold(right) == 0.8
    assert calibration.threshold(right[:19]) is None
    assert calibration.threshold([*right, *[(0.7, False)] * 5]) == 0.8
    assert calibration.threshold([(0.9, False)] * 3 + right) is None


async def test_calibration_measures_on_validated_placements(
    client: InProcessClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = tmp_path / "many"
    for number in range(24):
        put(base, f"in/invoice-{number}.txt", f"{number} {WORDS}")
    kb = await start(client, base)
    await scan_result(client, kb)
    await client.call("taxonomy.save", {"kb": kb, "taxonomy": BODY})
    await client.call("taxonomy.save", {"kb": kb, "status": "validated"})
    listed = (await client.call("doc.list", {"kb": kb}))["items"]
    choices = [{"doc": d["doc_id"], "category": "bills"} for d in listed]
    await client.call("placement.set", {"kb": kb, "placements": choices, "source": "human"})
    route_locally(monkeypatch, "classify")
    monkeypatch.setattr(stages, "CLASSIFIER_FACTORY", lambda home, key: Classifier("Admin"))

    found = (await job(client, "placement.calibrate", {"kb": kb}))["calibration"]
    assert found["validated"] == 24 and found["decisions"]["rules"] == 24
    assert found["thresholds"]["rules"] == 0.95 and found["thresholds"]["llm"] is None
    assert found["thresholds"]["classifier"] is not None
    assert calibration.floor(base_of(client, kb), 1, "classifier") is not None


def test_calibration_is_kept_on_this_machine_only(tmp_path: Path) -> None:
    from types import SimpleNamespace

    here: Any = SimpleNamespace(local_dir=tmp_path / "here")
    calibration.save(here, 1, {"thresholds": {"classifier": 0.9}})
    assert calibration.floor(here, 1, "classifier") == 0.9
    elsewhere: Any = SimpleNamespace(local_dir=tmp_path / "other-machine")
    assert calibration.floor(elsewhere, 1, "classifier") is None


def test_a_stage_decides_from_its_measured_threshold_or_never(tmp_path: Path) -> None:
    from types import SimpleNamespace

    here: Any = SimpleNamespace(local_dir=tmp_path)
    found = {"neighbours": 0.4, "rules": None, "llm": None}
    calibration.save(here, 1, {"thresholds": found, "decisions": {"rules": 30, "llm": 3}})
    assert calibration.decides_from(here, 1) == {
        "rules": calibration.NEVER,  # measured, and never precise enough
        "neighbours": 0.4,
        "classifier": 0.6,
        "llm": 0.6,
    }
    assert calibration.floor(here, 1, "rules") is None


async def test_an_existing_folder_of_another_case_is_reused(
    client: InProcessClient, tmp_path: Path
) -> None:
    base = tmp_path / "cased"
    put(base, "Travel/old.txt", "old")
    put(base, "in/invoice-1.txt", "one")
    kb = await start(client, base)
    await scan_result(client, kb)
    body = {"categories": [{"id": "t", "name": "travel", "match": {"names": ["invoice*"]}}]}
    await client.call("taxonomy.save", {"kb": kb, "taxonomy": body})
    await client.call("taxonomy.save", {"kb": kb, "status": "validated"})
    run = (await job(client, "placement.suggest", {"kb": kb}))["run_id"]
    made = await client.call("placement.plan", {"kb": kb, "run_id": run, "rationale": "sort"})
    shown = await client.call("plan.preview", {"kb": kb, "plan_id": made["plan_id"]})
    assert shown["ok"] and shown["folders"] == ["Travel"]
    assert [c["to"] for c in shown["changes"] if c["op"] == "move"] == ["Travel/invoice-1.txt"]
    assert not any(c["op"] == "mkdir" for c in shown["changes"])


async def test_what_the_user_validated_stays_theirs_after_the_apply(
    client: InProcessClient, kb: str
) -> None:
    run = (await job(client, "placement.suggest", {"kb": kb}))["run_id"]
    letter = await doc_id(client, kb, "in/zzz.txt")
    choice = {"doc": letter, "category": "travel"}
    await client.call("placement.set", {"kb": kb, "placements": [choice], "source": "human"})
    made = await client.call("placement.plan", {"kb": kb, "run_id": run, "rationale": "sort"})
    shown = await client.call("plan.preview", {"kb": kb, "plan_id": made["plan_id"]})
    wire = {"kb": kb, "plan_id": made["plan_id"], "confirm_token": shown["confirm_token"]}
    await client.call("plan.approve", wire)
    await job(client, "plan.apply", wire)
    record = base_of(client, kb).records.get("placement", letter)
    assert record and (record["stage"], record["status"]) == ("human", "applied")
    found = (await job(client, "placement.calibrate", {"kb": kb}))["calibration"]
    assert found["validated"] == 1


async def test_a_name_rule_does_not_take_its_whole_folder(
    client: InProcessClient, tmp_path: Path
) -> None:
    base = tmp_path / "inbox"
    for number in range(5):
        put(base, f"in/invoice-{number}.txt", f"bill {number}")
    for name in ("passport", "will", "resume", "photo", "lease"):
        put(base, f"in/{name}.txt", name)
    kb = await start(client, base)
    await scan_result(client, kb)
    await client.call("taxonomy.save", {"kb": kb, "taxonomy": BODY})
    await client.call("taxonomy.save", {"kb": kb, "status": "validated"})
    done = await job(client, "placement.suggest", {"kb": kb})
    assert done["counts"]["decided"] == 5
    none = await job(client, "placement.suggest", {"kb": kb, "selection": {"path_prefix": "x/"}})
    assert (none["counts"]["documents"], none["counts"]["decided"]) == (0, 0)


async def test_a_move_removed_from_the_plan_takes_its_category_along(
    client: InProcessClient, kb: str
) -> None:
    run = (await job(client, "placement.suggest", {"kb": kb}))["run_id"]
    made = await client.call("placement.plan", {"kb": kb, "run_id": run, "rationale": "sort"})
    shown = await client.call("plan.preview", {"kb": kb, "plan_id": made["plan_id"]})
    move = next(c["seq"] for c in shown["changes"] if c["op"] == "move")
    wire = {"kb": kb, "plan_id": made["plan_id"], "revision": shown["revision"]}
    await client.call("plan.amend", {**wire, "remove": [move]})
    after = await client.call("plan.preview", {"kb": kb, "plan_id": made["plan_id"]})
    assert not [c for c in after["changes"] if c["op"] in ("move", "set_category")]


async def test_a_taxonomy_written_since_it_was_read_is_not_overwritten(
    client: InProcessClient, kb: str
) -> None:
    await client.call("taxonomy.save", {"kb": kb, "taxonomy": {**BODY, "root": "new"}})
    read = (await client.call("kb.taxonomy", {"kb": kb}))["taxonomy"]["updated_at"]
    await client.call("taxonomy.save", {"kb": kb, "taxonomy": {**BODY, "root": "newer"}})
    wire = {"kb": kb, "status": "validated", "updated_at": read}
    if read != (await client.call("kb.taxonomy", {"kb": kb}))["taxonomy"]["updated_at"]:
        with pytest.raises(TctError) as caught:
            await client.call("taxonomy.save", wire)
        assert caught.value.data and caught.value.data["reason"] == "stale"
    with pytest.raises(TctError):
        await client.call("taxonomy.save", {**wire, "updated_at": "2000-01-01T00:00:00Z"})


async def test_a_large_filing_takes_several_plans(
    client: InProcessClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(placement_commands, "MAX_OPS_PER_PLAN", 5)
    base = tmp_path / "dump"
    for number in range(4):
        put(base, f"invoice-{number}.txt", f"bill {number}")
    kb = await start(client, base)
    await scan_result(client, kb)
    await client.call("taxonomy.save", {"kb": kb, "taxonomy": BODY})
    await client.call("taxonomy.save", {"kb": kb, "status": "validated"})
    run = (await job(client, "placement.suggest", {"kb": kb}))["run_id"]
    wire = {"kb": kb, "run_id": run, "rationale": "file"}
    left = []
    for _ in range(2):
        made = await client.call("placement.plan", wire)
        left.append(made["remaining"])
        shown = await client.call("plan.preview", {"kb": kb, "plan_id": made["plan_id"]})
        apply = {"kb": kb, "plan_id": made["plan_id"], "confirm_token": shown["confirm_token"]}
        await client.call("plan.approve", apply)
        await job(client, "plan.apply", apply)
    assert left == [2, 0] and len(list((base / "Admin" / "Bills").iterdir())) == 4
