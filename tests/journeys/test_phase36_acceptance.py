"""Phase 36 acceptance (ROADMAP AK6): structuring a synthetic corpus.

``tests/support/graph_truth.py`` stands for a model that read every document; the judgement of
bundles and of value is scripted from the ground truth with a 10 % error rate: this gates the
engine around them.

* bundles (``sirh``, ``household``): every exact duplicate found, pairwise F1 >= 0.85 of the
  relations, every planted contradiction open and listed by the health check;
* capitalisation (the three corpora): >= 80 % of the proposals are the truth's class, no document
  holding a decision in force is proposed for the trash, the applied plan is undone byte for byte;
* the beta scenario (slow, ``sirh`` M, about 10 minutes): discovery, bundles, capitalisation,
  ventilation and dialogue in turn on one base, the health check, then every plan undone.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from benchmarks import bundles, capitalisation, ventilation
from benchmarks.corpusgen.cache import ensure_corpus
from telcontar.core.client import InProcessClient
from tests.journeys.test_phase34_acceptance import check_dialogue, check_discovery, discover
from tests.journeys.test_phase35_acceptance import applied, files, undo
from tests.support.corpora import copy_corpus
from tests.support.graph_truth import Truth, populate
from tests.support.plans import apply_plan, approve, make_plan, preview
from tests.support.scan import base_of, open_client, scan_result, start


async def read_corpus(
    tct_home: Path, tmp_path: Path, corpus: str
) -> AsyncIterator[tuple[InProcessClient, str, Path, Truth]]:
    """A scanned base of a corpus with everything in it read, the clashes not yet found."""
    root = tmp_path / "base"
    truth = copy_corpus(ensure_corpus(corpus, "S"), root)
    async with open_client(tct_home) as client:
        kb = await start(client, root, truth["profile"])
        await scan_result(client, kb)
        if corpus == "labo":  # its truth has risks, a unit type research_papers does not define
            truth["knowledge_units"] = [u for u in truth["knowledge_units"] if u["type"] != "risk"]
        read = await populate(client, kb, truth, contradictions=False)
        yield client, kb, root, read


async def check_bundles(client: InProcessClient, kb: str, read: Truth) -> None:
    report = await bundles.scenario(client, kb, read.gt, read.kus)
    assert report["exact_found"] == report["exact_duplicates"] > 0, report
    assert report["f1"] >= 0.85, report
    planted = {
        frozenset((read.kus[c["ku_a"]], read.kus[c["ku_b"]])) for c in read.gt["contradictions"]
    }
    opened = (await client.call("contradiction.list", {"kb": kb, "limit": 200}))["items"]
    assert planted and planted <= {frozenset(k["id"] for k in c["kus"]) for c in opened}
    found = (await client.call("kb.check", {"kb": kb, "limit": 200}))["findings"]
    listed = next(f for f in found if f["kind"] == "open_contradictions")
    # AL9: the health check shows only those that change which document to read
    shown = {i["ref"] for i in listed["items"]}
    assert {c["id"] for c in opened if c["matters"]} <= shown
    assert not {c["id"] for c in opened if not c["matters"]} & shown


async def carried_out(client: InProcessClient, kb: str, root: Path, plan_id: str) -> None:
    """Approve and apply a plan that archives and trashes: each file leaves where it was."""
    await approve(client, kb, plan_id)
    shown = await preview(client, kb, plan_id, limit=5000)
    result = await apply_plan(client, kb, plan_id, shown["confirm_token"], timeout=600)
    assert result["state"] == "succeeded", result
    counts = result["result"]["counts"]
    assert not counts.get("failed") and not counts.get("skipped"), counts
    moved = [c for c in shown["changes"] if c["op"] in ("trash", "archive")]
    assert moved and not any((root / c["from"]).exists() for c in moved)
    assert all((root / c["to"]).is_file() for c in moved if c["op"] == "archive")


async def bundle_plan(client: InProcessClient, kb: str) -> str:
    """The plan the bundles ask for, as the ``tct-bundles`` skill makes it."""
    ops: dict[str, dict[str, Any]] = {}
    for bundle_id, _ in client.engine.resolve_kb(kb).records.live("bundle"):
        shown = await client.call("bundle.get", {"kb": kb, "bundle_id": bundle_id})
        for member in shown["members"]:
            parent = member["path"].rpartition("/")[0]
            if member["action"] == "trash":
                op = {"op": "trash", "doc": member["doc_id"], "reason": "bundle_duplicate"}
            elif member["action"] == "archive":
                dest = f"_archive/{parent}" if parent else "_archive"
                op = {"op": "archive", "doc": member["doc_id"], "dest": dest}
            else:
                continue
            ops[member["doc_id"]] = op
    return await make_plan(client, kb, list(ops.values()), "apply the bundles")


async def check_capitalisation(
    client: InProcessClient, kb: str, root: Path, truth: dict[str, Any]
) -> str:
    """Returns the id of the applied plan."""
    report = await capitalisation.scenario(client, kb, truth)
    assert report["agreement"] >= 0.8, report["confusion"]
    assert report["holders_proposed_for_trash"] == 0
    held = {
        row["path"]
        for row in await capitalisation.rows_of(client, kb)
        if row["features"]["in_force_decisions"]
    }
    plan_id = str(report["plan_id"])
    shown = await preview(client, kb, plan_id, limit=5000)
    assert not {c["from"] for c in shown["changes"] if c["op"] == "trash"} & held
    await carried_out(client, kb, root, plan_id)
    return plan_id


@pytest.mark.parametrize(
    "corpus",
    [
        "sirh",
        pytest.param("household", marks=pytest.mark.slow),
        pytest.param("labo", marks=pytest.mark.slow),
    ],
)
async def test_the_corpus_is_structured(tct_home: Path, tmp_path: Path, corpus: str) -> None:
    async for client, kb, root, read in read_corpus(tct_home, tmp_path, corpus):
        if corpus != "labo":  # its planted clashes are between units of types its profile lacks
            await check_bundles(client, kb, read)
        before = files(root)
        await undo(client, kb, await check_capitalisation(client, kb, root, read.gt))
        assert files(root) == before


@pytest.mark.slow
async def test_the_six_journeys_run_in_turn_on_one_base(tct_home: Path, tmp_path: Path) -> None:
    root = tmp_path / "base"
    gt = copy_corpus(ensure_corpus("sirh", "M"), root)
    async with open_client(tct_home) as client:
        kb = await start(client, root, gt["profile"])
        await scan_result(client, kb)

        async def same() -> InProcessClient:
            return client

        # the M corpus carries clutter the truth does not list: count what is really there
        present = set(files(root).values()) - {"folder"}
        rounds, done, _ = await discover(client, kb, gt, same)
        unread = base_of(client, kb).state.query(
            "SELECT content_id FROM contents WHERE failed_reason IS NOT NULL"
        )
        check_discovery(rounds, done, len(present) - len(unread))
        read = await populate(client, kb, gt, contradictions=False)
        before = files(root)

        await check_bundles(client, kb, read)
        plans = [await bundle_plan(client, kb)]
        await carried_out(client, kb, root, plans[0])
        plans.append(await check_capitalisation(client, kb, root, gt))

        report = await ventilation.scenario(client, kb, gt)
        run = {"kb": kb, "run_id": report.pop("run_id"), "rationale": "file the documents"}
        report.pop("rows")
        print(report)  # reported, not gated: the base has already been thinned out
        plans.append((await client.call("placement.plan", run))["plan_id"])
        await approve(client, kb, plans[-1])
        await applied(client, kb, root, await preview(client, kb, plans[-1], limit=5000))

        await check_dialogue(client, kb, read)
        found = (await client.call("kb.check", {"kb": kb}))["findings"]
        clashes = next(f for f in found if f["kind"] == "open_contradictions")
        # AL9: `tct contradictions` keeps them all; the check shows those still between two
        # documents a reader opens (the plans archived or trashed the others' texts)
        listed = await client.call("contradiction.list", {"kb": kb, "limit": 200})
        assert listed["count"] >= len(gt["contradictions"]) and not listed["truncated"]
        assert clashes["count"] == sum(c["matters"] for c in listed["items"]) > 0

        for plan_id in reversed(plans):
            await undo(client, kb, plan_id)
        assert files(root) == before
