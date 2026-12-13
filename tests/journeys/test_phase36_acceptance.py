"""Phase 36 acceptance (ROADMAP AK6): structuring a synthetic corpus.

``tests/support/graph_truth.py`` stands for a model that read every document, and the judgement of
value is scripted from the ground truth with a 10 % error rate: this gates the engine around them.

* capitalisation: >= 80 % of the proposals are the truth's class, no document holding a decision
  in force is proposed for the trash, and the applied plan is undone byte for byte.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from benchmarks import capitalisation
from benchmarks.corpusgen.cache import ensure_corpus
from telcontar.core.client import InProcessClient
from tests.journeys.test_phase35_acceptance import files, undo
from tests.support.corpora import copy_corpus
from tests.support.graph_truth import populate
from tests.support.plans import apply_plan, approve, preview
from tests.support.scan import open_client, scan_result, start


async def read_corpus(
    tct_home: Path, tmp_path: Path, corpus: str
) -> AsyncIterator[tuple[InProcessClient, str, Path, dict[str, Any]]]:
    """A scanned base of a corpus with everything in it read."""
    root = tmp_path / "base"
    truth = copy_corpus(ensure_corpus(corpus, "S"), root)
    async with open_client(tct_home) as client:
        kb = await start(client, root, truth["profile"])
        await scan_result(client, kb)
        if corpus == "labo":  # its truth has risks, a unit type research_papers does not define
            truth["knowledge_units"] = [u for u in truth["knowledge_units"] if u["type"] != "risk"]
        await populate(client, kb, truth)
        yield client, kb, root, truth


async def check_capitalisation(
    client: InProcessClient, kb: str, root: Path, truth: dict[str, Any]
) -> None:
    before = files(root)
    report = await capitalisation.scenario(client, kb, truth)
    assert report["agreement"] >= 0.8, report["confusion"]
    assert report["holders_proposed_for_trash"] == 0
    await approve(client, kb, report["plan_id"])
    shown = await preview(client, kb, report["plan_id"], limit=5000)
    held = {
        row["path"]
        for row in await capitalisation.rows_of(client, kb)
        if row["features"]["in_force_decisions"]
    }
    trashed = {c["from"] for c in shown["changes"] if c["op"] == "trash"}
    archived = [c for c in shown["changes"] if c["op"] == "archive"]
    assert trashed and archived and not trashed & held
    result = await apply_plan(client, kb, shown["plan_id"], shown["confirm_token"])
    assert result["state"] == "succeeded", result
    counts = result["result"]["counts"]
    assert not counts.get("failed") and not counts.get("skipped"), counts
    assert not any((root / c["from"]).exists() for c in shown["changes"])
    assert all((root / c["to"]).is_file() for c in archived)
    await undo(client, kb, shown["plan_id"])
    assert files(root) == before


async def test_the_sirh_corpus_is_structured(tct_home: Path, tmp_path: Path) -> None:
    async for client, kb, root, truth in read_corpus(tct_home, tmp_path, "sirh"):
        await check_capitalisation(client, kb, root, truth)


@pytest.mark.slow
@pytest.mark.parametrize("corpus", ["household", "labo"])
async def test_the_other_corpora_are_structured(
    tct_home: Path, tmp_path: Path, corpus: str
) -> None:
    async for client, kb, root, truth in read_corpus(tct_home, tmp_path, corpus):
        await check_capitalisation(client, kb, root, truth)
