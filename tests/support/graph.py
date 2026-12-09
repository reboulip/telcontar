"""A small world of records for the graph tests: documents with fragments, then concepts, people,
an event, relations (one in the migrated 1.x shape), knowledge units and a contradiction."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

import pytest

from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.graph.store import GraphStore, make_engine
from tests.support.documents import SCAN_1, Repos, content_id, make_repos

AT = "2026-12-09T09:00:00.000Z"
ENGINES = ("relate", "ladybug")


def require_engine(name: str) -> None:
    """Skip a test when an engine is not installed, saying so. ``TCT_REQUIRE_GRAPH_ENGINES=1``
    (set in CI) turns the skip into a failure, so an engine cannot go untested unnoticed."""
    try:
        make_engine(name)
    except TctError as exc:
        if exc.code != ErrorCode.not_supported or os.environ.get("TCT_REQUIRE_GRAPH_ENGINES"):
            raise
        pytest.skip(f"graph engine {name!r} is not installed: {exc.message}")


@dataclass
class World:
    repos: Repos
    docs: dict[str, str]
    contents: dict[str, str]
    fragments: dict[str, str]


def graph_record(repos: Repos, record_kind: str, record_id: str, /, **data: object) -> None:
    repos.store.upsert(record_kind, record_id, {"at": AT, **data})


def make_world(root: Path) -> World:
    """Two documents (same folder), one more in another folder, three fragments."""
    root.mkdir(parents=True, exist_ok=True)
    repos = make_repos(root)
    docs: dict[str, str] = {}
    contents: dict[str, str] = {}
    fragments: dict[str, str] = {}
    with repos.store.batch():
        for name, path in {
            "charter": "project/charter.docx",
            "plan": "project/plan.xlsx",
            "memo": "archive/memo.txt",
        }.items():
            contents[name] = content_id(name)
            repos.contents.ensure(contents[name], size=10)
            docs[name] = repos.docs.create(path, contents[name], scan=SCAN_1)
        for name, locator in (("charter", "page=1"), ("charter", "page=2"), ("plan", "sheet=1")):
            fragment_id = f"{contents[name]}#{locator}"
            fragments[f"{name}:{locator}"] = fragment_id
            repos.store.upsert("fragment", fragment_id, {"seq": 1, "locator": locator})
    repos.clock.advance(minutes=1)
    return World(repos, docs, contents, fragments)


def add_knowledge(world: World) -> None:
    """Concepts, entities, an event, relations, knowledge units and a contradiction."""
    r = world.repos
    graph_record(
        r,
        "concept",
        "C1",
        pref_label="Work package 7",
        concept_type="work_package",
        alt_labels=["WP7", "Lot 7"],
        definition="The migration work.",
        status="validated",
    )
    graph_record(r, "concept", "C2", pref_label="WP seven", status="merged", merged_into="C1")
    graph_record(
        r, "entity", "person:ada", kind="person", name="Ada", aliases=["A. L."], status="proposed"
    )
    graph_record(
        r,
        "entity",
        "organisation:acme",
        kind="organisation",
        name="Acme",
        org_kind="supplier",
        status="proposed",
    )
    graph_record(
        r, "event", "E1", label="Kick-off", kind="milestone", date="2026-01-12", status="proposed"
    )
    graph_record(
        r,
        "event",
        "1x-9",
        sentence="Old milestone",
        date="2025-05-01",
        status="proposed",
        source="migrated_1x",
    )
    graph_record(
        r,
        "relation",
        "LEADS||person:ada|C2",
        type="LEADS",
        **{"from": "person:ada"},
        to="C2",
        source="llm",
        producer="skill@1",
        confidence=0.9,
        status="proposed",
        evidence=[{"fragment": world.fragments["charter:page=1"], "quote": "Ada leads"}],
    )
    graph_record(
        r,
        "relation",
        "SUPPLIES||organisation:acme|C1",
        type="SUPPLIES",
        **{"from": "organisation:acme"},
        to="C1",
        status="validated",
        valid_from="2026-02-01",
    )
    graph_record(
        r,
        "relation",
        "AUTHOR_OF|author|person:ada|" + world.contents["charter"],
        type="AUTHOR_OF",
        role="author",
        **{"from": "person:ada"},
        to=world.contents["charter"],
        source="migrated_1x",
        status="proposed",
    )
    graph_record(
        r,
        "relation",
        "MENTIONED_IN||person:ada|" + content_id("gone"),
        type="MENTIONED_IN",
        **{"from": "person:ada"},
        to=content_id("gone"),
        source="migrated_1x",
        status="proposed",
    )  # no document has this content
    graph_record(
        r,
        "relation",
        "SUPERSEDES||" + world.docs["plan"] + "|" + world.docs["charter"],
        type="SUPERSEDES",
        **{"from": world.docs["plan"]},
        to=world.docs["charter"],
        status="validated",
    )
    graph_record(
        r, "relation", "NOPE||C1|C1", type="NOPE", **{"from": "C1"}, to="C1", status="proposed"
    )  # an unknown type
    graph_record(
        r,
        "ku",
        "K1",
        type="decision",
        statement="Use Relate.",
        rationale="Faster.",
        date="2026-03-01",
        validity="in_force",
        status="proposed",
        provenance={
            "fragment": world.fragments["charter:page=2"],
            "source": "llm",
            "producer": "skill@1",
            "confidence": 0.8,
        },
        about=["C2", "C1"],
    )
    graph_record(
        r,
        "ku",
        "K2",
        type="decision",
        statement="Use Ladybug.",
        validity="replaced",
        status="proposed",
        provenance={
            "fragment": world.fragments["plan:sheet=1"],
            "source": "llm",
            "producer": "skill@1",
            "confidence": 0.7,
        },
        about=["C1"],
    )
    graph_record(
        r,
        "contradiction",
        "X1",
        kus=["K1", "K2"],
        about=["C1"],
        why="Two engines.",
        status="open",
        source="llm",
        producer="skill@1",
        confidence=0.7,
    )
    r.store.flush()


def graph_store(world: World, directory: Path, engine: str) -> GraphStore:
    return GraphStore(world.repos.store, world.repos.layout, directory / "graph", lambda: engine)
