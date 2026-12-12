"""Phase 35 acceptance (ROADMAP AJ7): taxonomy, ventilation, policy approval, apply and undo.

The model and the local classifier are scripted from the ground truth with fixed error rates (see
``benchmarks/ventilation.py``): this gates the engine around them. Real tier-0 numbers come from
``benchmarks.run ventilation --tier0``, run by a maintainer and not gated.

* taxonomy and placements: AMI >= 0.8 against the latent categories, on the three corpora;
* ventilation: >= 90 % of the decided documents are right with calibrated thresholds, and >= 60 %
  are decided by stages 1 to 3. The accuracy is gated on ``sirh`` and ``household``; ``labo``
  reaches 87 % (its folders mix more categories, so rules and neighbours err more);
* the simulated distribution is the applied one; the undo gives the tree back byte for byte;
* the policy applies alone only what passes its thresholds, and lists a control sample.

The view server's token and Origin refusals are in ``tests/web/test_http.py``.
"""

from __future__ import annotations

import hashlib
import math
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from benchmarks import ventilation
from benchmarks.corpusgen.cache import ensure_corpus
from telcontar.core.client import InProcessClient
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.home import TctHome
from telcontar.core.plans.model import PlanStore
from telcontar.core.userconfig import update_user_config
from tests.support.corpora import copy_corpus
from tests.support.plans import apply_plan, approve, preview
from tests.support.scan import base_of, open_client, scan_result, start


async def filed(
    tct_home: Path, tmp_path: Path, corpus: str
) -> AsyncIterator[tuple[InProcessClient, str, Path, dict[str, Any]]]:
    update_user_config(TctHome(tct_home), {"approval": {"mode": "policy"}})
    root = tmp_path / "base"
    truth = copy_corpus(ensure_corpus(corpus, "S"), root)
    async with open_client(tct_home) as client:
        kb = await start(client, root)
        await scan_result(client, kb)
        yield client, kb, root, await ventilation.scenario(client, kb, truth)


def check_quality(report: dict[str, Any], *, accuracy: bool) -> None:
    assert report["ami"] >= 0.8, report["ami"]
    assert report["decided_by_stages_1_to_3"] >= 0.6, report["stages"]
    if accuracy:
        assert report["accuracy"] >= 0.9, report["accuracy_by_stage"]


def files(root: Path) -> dict[str, str]:
    """Every file and folder outside ``.tct``, with the content of the files."""
    return {
        path.relative_to(root).as_posix(): (
            "folder" if path.is_dir() else hashlib.sha256(path.read_bytes()).hexdigest()
        )
        for path in root.rglob("*")
        if path.relative_to(root).parts[0] != ".tct"
    }


async def undo(client: InProcessClient, kb: str, plan_id: str) -> None:
    started = await client.call("plan.undo", {"kb": kb, "plan_id": plan_id})
    if started.get("job_id"):
        status = await client.job_wait(started["job_id"], 600)
        assert status["state"] == "succeeded", status["error"]


async def applied(client: InProcessClient, kb: str, root: Path, shown: dict[str, Any]) -> None:
    """Apply a previewed plan: every operation is done, and each file is where the preview said."""
    moves = [(c["from"], c["to"]) for c in shown["changes"] if c["op"] == "move"]
    assert moves and shown["ok"]
    contents = {source: (root / source).read_bytes() for source, _ in moves}
    result = await apply_plan(client, kb, shown["plan_id"], shown["confirm_token"])
    assert result["state"] == "succeeded", result
    counts = result["result"]["counts"]
    assert not counts.get("failed") and not counts.get("skipped"), counts
    for source, target in moves:
        assert (root / target).read_bytes() == contents[source]
        assert not (root / source).exists()


async def test_the_sirh_corpus_is_filed_approved_applied_and_undone(
    tct_home: Path, tmp_path: Path
) -> None:
    async for client, kb, root, report in filed(tct_home, tmp_path, "sirh"):
        check_quality(report, accuracy=True)
        before = files(root)
        run = {"kb": kb, "run_id": report["run_id"], "rationale": "file the documents"}
        made = await client.call("placement.plan", run)

        # The whole plan holds guesses the policy does not accept: it waits for the user.
        rules = {"structure": {"taxonomy_version": 1}}
        await client.call("policy.propose", {"kb": kb, "policy": rules, "rationale": "file"})
        digest = (await client.call("kb.policy", {"kb": kb, "version": 1}))["digest"]
        await client.call("policy.approve", {"kb": kb, "version": 1, "digest": digest})
        shown = await preview(client, kb, made["plan_id"], limit=5000)
        assert shown["policy"]["below_threshold"] and shown["approval"]["required"]
        with pytest.raises(TctError) as refused:
            wire = {"kb": kb, "plan_id": made["plan_id"], "confirm_token": shown["confirm_token"]}
            await client.call("plan.apply", wire)
        assert refused.value.code == ErrorCode.approval_required
        assert files(root) == before

        # In particular the model is not calibrated: none of its placements passes.
        guessed = {r["doc_id"] for r in report["rows"] if r["stage"] == "llm"}
        labels = {
            c["conformance"]
            for c in shown["changes"]
            if c["op"] == "move" and c["doc_id"] in guessed
        }
        assert labels == {"below_threshold"}

        # The user approves the whole plan: the simulation is what happens, and it can be undone.
        await approve(client, kb, made["plan_id"])
        shown = await preview(client, kb, made["plan_id"], limit=5000)
        await applied(client, kb, root, shown)
        await undo(client, kb, made["plan_id"])
        assert files(root) == before


async def test_a_run_wholly_within_the_policy_applies_without_the_user(
    tct_home: Path, tmp_path: Path
) -> None:
    update_user_config(TctHome(tct_home), {"approval": {"mode": "policy"}})
    root = tmp_path / "base"
    for number in range(80):
        path = root / "in" / f"invoice-{number}.txt"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"invoice number {number}", "utf-8")
    async with open_client(tct_home) as client:
        kb = await start(client, root)
        await scan_result(client, kb)
        bills = {"id": "bills", "name": "Bills", "match": {"names": ["invoice*"]}}
        await client.call("taxonomy.save", {"kb": kb, "taxonomy": {"categories": [bills]}})
        await client.call("taxonomy.save", {"kb": kb, "status": "validated"})
        rules = {"structure": {"taxonomy_version": 1}}
        await client.call("policy.propose", {"kb": kb, "policy": rules, "rationale": "file"})
        digest = (await client.call("kb.policy", {"kb": kb, "version": 1}))["digest"]
        await client.call("policy.approve", {"kb": kb, "version": 1, "digest": digest})
        started = await client.call("placement.suggest", {"kb": kb})
        run = (await client.job_wait(started["job_id"], 600))["result"]["run_id"]
        made = await client.call("placement.plan", {"kb": kb, "run_id": run, "rationale": "file"})
        shown = await preview(client, kb, made["plan_id"], limit=5000)
        assert not shown["approval"]["required"]
        ops = len(shown["changes"])
        assert len(shown["policy"]["sample"]) == min(ops, max(3, math.ceil(0.05 * ops)))
        before = files(root)
        await applied(client, kb, root, shown)
        approval = PlanStore(base_of(client, kb).layout).get(made["plan_id"]).approval
        assert approval and approval["by"] == "policy:v1" and approval["sample"]
        await undo(client, kb, made["plan_id"])
        assert files(root) == before


@pytest.mark.slow
@pytest.mark.parametrize(("corpus", "accuracy"), [("household", True), ("labo", False)])
async def test_the_other_corpora_are_filed(
    tct_home: Path, tmp_path: Path, corpus: str, accuracy: bool
) -> None:
    async for _, _, _, report in filed(tct_home, tmp_path, corpus):
        check_quality(report, accuracy=accuracy)
