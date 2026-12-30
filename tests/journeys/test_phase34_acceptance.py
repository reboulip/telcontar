"""Phase 34 acceptance (ROADMAP AI7): the graph, the discovery and the dialogue on the ``sirh`` corpus.

* the graph rebuilt from the records equals the graph built write by write, value by value (NULL is
  not an empty string, ``0`` is not ``False``), on both engines, and the two engines agree;
* the dialogue question set, asked by a model-free client that follows the ``tct-dialogue`` skill:
  at least 22 of 24 answers correct, 22 cited from the right fragment, none from a replaced
  decision or a superseded document;
* the discovery: rounds of at most ``min(30, 10 %)`` documents, every zone read, at most 3 rounds,
  a sheet that carries the world model, a session that survives a restart.

S runs in the default suite on Relate. The LadybugDB variant and every M scenario are ``slow``.

Limits, by design: the asker sees only the question, but it is not a model: it measures retrieval
and citation. The "main actors" and the theme the discovery writes are copies of the world model
(the generator declares them, it does not plant them in the documents).
"""

from __future__ import annotations

import math
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from benchmarks.corpusgen.cache import ensure_corpus
from telcontar.core.client import InProcessClient
from telcontar.core.graph.store import GraphStore
from telcontar.core.home import TctHome
from telcontar.core.identity import BEGIN_MARKER, END_MARKER
from telcontar.core.userconfig import update_user_config
from tests.support import graph_truth
from tests.support import scripted_dialogue as dialogue
from tests.support.corpora import copy_corpus
from tests.support.graph import require_engine
from tests.support.scan import base_of, open_client, scan_result, start

CORPUS = ("sirh", "S")
ENGINES_UNDER_TEST = ["relate", pytest.param("ladybug", marks=pytest.mark.slow)]


def exact(rows: list[tuple[Any, ...]]) -> list[tuple[Any, ...]]:
    """Rows with the type of every value: ``None`` and ``""``, ``0`` and ``False`` stay different."""
    return sorted((tuple((type(v).__name__, v) for v in row) for row in rows), key=repr)  # type: ignore[arg-type]


async def build(
    tct_home: Path, tmp_path: Path, engine: str, size: str = "S"
) -> AsyncIterator[tuple[InProcessClient, str, graph_truth.Truth]]:
    require_engine(engine)
    update_user_config(TctHome(tct_home), {"graph": {"engine": engine}})
    source = ensure_corpus("sirh", size)
    root = tmp_path / f"base-{engine}"
    gt = copy_corpus(source, root)
    async with open_client(tct_home) as client:
        kb = await start(client, root, "is_it_project")
        await scan_result(client, kb)
        truth = await graph_truth.populate(client, kb, gt)
        yield client, kb, truth


async def populated(
    tct_home: Path, tmp_path: Path, engine: str, size: str = "S"
) -> tuple[Any, str, graph_truth.Truth, Any]:
    """The open generator, to keep the client alive: ``(client, kb, truth, generator)``."""
    generator = build(tct_home, tmp_path, engine, size)
    client, kb, truth = await generator.__anext__()
    return client, kb, truth, generator


async def finish(generator: Any) -> None:
    await generator.aclose()


async def check_dialogue(client: InProcessClient, kb: str, truth: graph_truth.Truth) -> None:
    assert truth.unmapped == []  # every document the truth names exists in the product
    answers = [await dialogue.ask(client, kb, q["q"]) for q in truth.gt["questions"]]
    result = dialogue.score(truth, answers)
    assert result.total == 24
    shown = "\n".join(result.misses)
    assert result.unsourced == 0, shown  # every answer came through the graph
    assert result.correct >= 22, shown
    assert result.source_match >= 22, shown
    assert result.superseded == 0, shown


@pytest.mark.parametrize("engine", ENGINES_UNDER_TEST)
async def test_the_dialogue_and_the_rebuilt_graph_on_sirh_s(
    tct_home: Path, tmp_path: Path, engine: str
) -> None:
    client, kb, truth, generator = await populated(tct_home, tmp_path, engine)
    try:
        await check_dialogue(client, kb, truth)
        store = base_of(client, kb).graph
        assert store.engine == engine
        built_nodes, built_edges = store.dump()
        report = store.rebuild()
        rebuilt_nodes, rebuilt_edges = store.dump()
        assert (report.nodes, report.relations) == (len(built_nodes), len(built_edges))
        assert exact(rebuilt_nodes) == exact(built_nodes)
        assert exact(rebuilt_edges) == exact(built_edges)
        counts = store.counts()
        assert counts[0] > 300 and counts[1] > 400  # the truth is in there
    finally:
        await finish(generator)


@pytest.mark.slow
async def test_both_engines_hold_the_same_graph_on_sirh_s(tct_home: Path, tmp_path: Path) -> None:
    """The records of one base, loaded into each engine: the same nodes and edges, value by value."""
    require_engine("ladybug")
    client, kb, _, generator = await populated(tct_home, tmp_path, "relate")
    try:
        base = base_of(client, kb)
        base.graph.rebuild()
        relate = base.graph.dump()
        other = GraphStore(base.records, base.layout, tmp_path / "ladybug-graph", lambda: "ladybug")
        try:
            other.rebuild()
            ladybug = other.dump()
        finally:
            other.close()
        assert exact(relate[0]) == exact(ladybug[0])
        assert exact(relate[1]) == exact(ladybug[1])
    finally:
        await finish(generator)


# -- discovery ---------------------------------------------------------------------------------


PRODUCER = "scripted / discover@1"


async def discover(
    client: InProcessClient, kb: str, gt: dict[str, Any], restart: Any
) -> tuple[list[dict[str, Any]], dict[str, Any], InProcessClient]:
    """The loop of the ``tct-discover`` skill with no model: sample, "read", save the world model.
    After the first round ``restart`` gives a client on a new engine: the daemon was killed and
    started again, and the session must carry on."""
    world = gt["world"]
    names = {p["id"]: p["name"] for p in world["people"]}
    sections = [
        {"name": "theme_domain", "text": world["theme"], "producer": PRODUCER},
        {"name": "main_actors", "text": ", ".join(names[a] for a in world["main_actors"]),
         "producer": PRODUCER},
    ]  # fmt: skip
    rounds: list[dict[str, Any]] = []
    done: dict[str, Any] = {}
    for number in range(3):
        if number == 1:
            client = await restart()
        sampled = await client.engine.call("discovery.sample", {"kb": kb}, actor="mcp:scripted")
        rounds.append(sampled)
        belief = {"about": "theme_domain", "statement": world["theme"], "confidence": 0.6,
                  "producer": PRODUCER}  # fmt: skip
        if sampled["hypotheses"]:
            belief["id"] = sampled["hypotheses"][0]["id"]  # the same belief again, not a new one
        done = await client.engine.call(
            "discovery.save",
            {"kb": kb, "session_id": sampled["session_id"],
             "read": [p["doc_id"] for p in sampled["picks"]],
             "hypotheses": [belief], "sections": sections},
            actor="mcp:scripted",
        )  # fmt: skip
        if done["stop"]["zones_covered"] and done["stop"]["stable"]:
            break
    done = await client.engine.call(
        "discovery.save",
        {"kb": kb, "session_id": rounds[-1]["session_id"], "close": True, "reason": "scripted"},
        actor="mcp:scripted",
    )
    return rounds, done, client


def check_discovery(rounds: list[dict[str, Any]], done: dict[str, Any], expected: int) -> None:
    assert 2 <= len(rounds) <= 3
    population = rounds[0]["population"]  # one per content, clutter included
    assert population == expected
    limit = min(30, math.ceil(0.10 * population))
    seen: list[str] = []
    for found in rounds:
        assert 0 < len(found["picks"]) <= limit
        seen += [p["doc_id"] for p in found["picks"]]
    assert len(seen) == len(set(seen))  # no document twice
    assert done["stop"]["zones_covered"] and done["stop"]["agreed"] and done["stop"]["done"]
    assert len({r["session_id"] for r in rounds}) == 1  # the restart resumed the same session


@pytest.mark.parametrize("size", ["S", pytest.param("M", marks=pytest.mark.slow)])
async def test_the_discovery_samples_covers_and_survives_a_restart(
    tct_home: Path, tmp_path: Path, size: str
) -> None:
    root = tmp_path / "base"
    gt = copy_corpus(ensure_corpus("sirh", size), root)
    (root / "README.md").write_text(
        f"# Valmère\n\n{BEGIN_MARKER}\n{END_MARKER}\n", encoding="utf-8"
    )
    population = len({d["content_id"] for d in (*gt["documents"], *gt["clutter"])})
    contexts = [open_client(tct_home), open_client(tct_home)]
    first = await contexts[0].__aenter__()
    kb = await start(first, root, "is_it_project")
    await scan_result(first, kb)
    # the scan found the contents that cannot be read (encrypted, corrupt, system files): not sampled
    unread = base_of(first, kb).state.query(
        "SELECT content_id FROM contents WHERE failed_reason IS NOT NULL"
    )
    assert unread
    entered = [contexts[0]]

    async def restart() -> InProcessClient:
        """The first engine stops (it held the write lock) and a new one starts on the same home."""
        await contexts[0].__aexit__(None, None, None)
        entered.pop()
        second = await contexts[1].__aenter__()
        entered.append(contexts[1])
        await second.open_kb(root)
        return second  # type: ignore[no-any-return]

    try:
        rounds, done, last = await discover(first, kb, gt, restart)
        shown = await last.engine.call("kb.readme", {"kb": kb}, actor="cli")
    finally:
        for context in entered:
            await context.__aexit__(None, None, None)
    check_discovery(rounds, done, population - len(unread))
    sections = {s["name"]: s for s in shown["sections"]}
    assert {"theme_domain", "main_actors"} <= set(sections)
    assert gt["world"]["theme"] in shown["text"]
    for actor in gt["world"]["main_actors"]:
        person = next(p for p in gt["world"]["people"] if p["id"] == actor)
        assert person["name"] in shown["text"]
    text = (root / "README.md").read_text(encoding="utf-8")
    assert gt["world"]["theme"] in text and text.startswith("# Valmère")


@pytest.mark.slow
async def test_the_dialogue_on_sirh_m(tct_home: Path, tmp_path: Path) -> None:
    client, kb, truth, generator = await populated(tct_home, tmp_path, "relate", "M")
    try:
        await check_dialogue(client, kb, truth)
    finally:
        await finish(generator)
