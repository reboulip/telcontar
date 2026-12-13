"""The contract of a graph engine, run on both: the same records give the same graph, a write
applied in place equals a rebuild, values survive, statements are classified, and the engine never
reads the user's home folder."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from telcontar.core.graph.ontology import GRAPH_SCHEMA
from telcontar.core.graph.ontology import EDGE_COLUMNS, NODE_COLUMNS
from telcontar.core.graph.projection import project_all
from telcontar.core.graph.store import GraphStore
from tests.support.graph import (
    ENGINES,
    World,
    add_knowledge,
    graph_record,
    graph_store,
    make_world,
    require_engine,
)


@pytest.fixture(params=ENGINES)
def engine(request: pytest.FixtureRequest) -> str:
    require_engine(request.param)
    return str(request.param)


@pytest.fixture
def world(tmp_path: Path) -> World:
    value = make_world(tmp_path / "base")
    add_knowledge(value)
    return value


@pytest.fixture
def store(world: World, tmp_path: Path, engine: str):  # type: ignore[no-untyped-def]
    opened = graph_store(world, tmp_path / "local", engine)
    yield opened
    opened.close()


def expected_dump(world: World):  # type: ignore[no-untyped-def]
    graph = project_all(world.repos.store)
    nodes = [
        (label, *(row[c] for c in NODE_COLUMNS))
        for label, rows in graph.nodes.items()
        for row in rows
    ]
    edges = [
        (key[0], *(row[c] for c in EDGE_COLUMNS))
        for key, rows in graph.rels.items()
        for row in rows
    ]
    return sorted(nodes, key=repr), sorted(edges, key=repr)


def test_a_rebuild_loads_exactly_what_the_projection_says(world: World, store: GraphStore) -> None:
    report = store.rebuild()
    nodes, edges = expected_dump(world)
    assert (report.nodes, report.relations) == (len(nodes), len(edges)) and report.skipped == 2
    assert store.counts() == (len(nodes), len(edges))
    got_nodes, got_edges = store.dump()
    assert [tuple(row) for row in got_nodes] == nodes  # NULL stays NULL, text stays text
    assert [tuple(row) for row in got_edges] == edges


def test_both_engines_hold_the_same_graph(world: World, tmp_path: Path) -> None:
    require_engine("relate")
    require_engine("ladybug")
    dumps = []
    for name in ENGINES:
        opened = graph_store(world, tmp_path / name, name)
        try:
            opened.rebuild()
            dumps.append(opened.dump())
        finally:
            opened.close()
    assert dumps[0] == dumps[1]


def test_a_read_finds_a_stale_graph_and_rebuilds_first(world: World, store: GraphStore) -> None:
    before = store.counts()
    assert before == first_counts(world)
    graph_record(world.repos, "concept", "C3", pref_label="New", status="proposed")
    world.repos.store.flush()
    assert store.counts()[0] == before[0] + 1  # no apply was called: the stamps said "changed"


def test_a_write_applied_in_place_equals_a_rebuild(world: World, store: GraphStore) -> None:
    store.rebuild()
    graph_record(
        world.repos, "concept", "C3", pref_label="Fresh", alt_labels=["F"], status="proposed"
    )
    graph_record(
        world.repos,
        "relation",
        "LEADS||person:ada|C3",
        type="LEADS",
        **{"from": "person:ada"},
        to="C3",
        confidence=0.5,
        status="proposed",
    )
    graph_record(
        world.repos,
        "ku",
        "K1",
        type="decision",
        statement="Use Relate, then Ladybug.",
        validity="in_force",
        status="proposed",
        about=["C3"],
        provenance={
            "fragment": world.fragments["charter:page=1"],
            "source": "llm",
            "producer": "skill@1",
            "confidence": 0.9,
        },
    )
    world.repos.store.flush()
    changes = [("concept", "C3"), ("relation", "LEADS||person:ada|C3"), ("ku", "K1")]
    assert store.apply(changes) is True
    in_place = store.dump()
    store.rebuild()
    assert store.dump() == in_place  # also: K1 lost its old ABOUT edges to C1


def test_applying_twice_changes_nothing(world: World, store: GraphStore) -> None:
    store.rebuild()
    graph_record(world.repos, "concept", "C3", pref_label="Fresh", status="proposed")
    world.repos.store.flush()
    assert store.apply([("concept", "C3")])
    first = store.dump()
    assert store.apply([("concept", "C3")]) is True and store.dump() == first


def test_an_apply_gives_up_when_other_files_changed_or_a_merge_is_written(
    world: World, store: GraphStore
) -> None:
    store.rebuild()
    world.repos.docs.create("new/file.txt", "sha256:" + "1" * 64, scan="01JD0000000000000000000009")
    graph_record(world.repos, "concept", "C3", pref_label="Fresh", status="proposed")
    world.repos.store.flush()
    assert (
        store.apply([("concept", "C3")]) is False
    )  # a doc file changed too: the next read rebuilds
    assert store.counts()[0] == len(expected_dump(world)[0])
    graph_record(
        world.repos, "concept", "C4", pref_label="Loser", status="merged", merged_into="C3"
    )
    world.repos.store.flush()
    assert store.apply([("concept", "C4")]) is False


def test_a_write_after_a_merge_does_not_hide_the_merge(world: World, store: GraphStore) -> None:
    """The merge is not applied in place. The next write to the same file must not be applied in
    place either (its stamp looks like an ordinary change), or the merge is never seen."""
    store.rebuild()
    graph_record(world.repos, "concept", "C3", pref_label="Winner", status="proposed")
    graph_record(world.repos, "concept", "C4", pref_label="Loser", status="proposed")
    world.repos.store.flush()
    assert store.apply([("concept", "C3"), ("concept", "C4")]) is True
    graph_record(
        world.repos, "concept", "C4", pref_label="Loser", status="merged", merged_into="C3"
    )
    world.repos.store.flush()
    assert store.apply([("concept", "C4")]) is False
    graph_record(world.repos, "concept", "C5", pref_label="Later", status="proposed")
    world.repos.store.flush()
    assert store.apply([("concept", "C5")]) is False  # stale: only a rebuild can follow the merge
    seen = store.dump()
    store.rebuild()
    assert store.dump() == seen


def test_apply_never_opens_the_store(world: World, tmp_path: Path, engine: str) -> None:
    cold = graph_store(world, tmp_path / "cold", engine)
    graph_record(world.repos, "concept", "C3", pref_label="Fresh", status="proposed")
    assert cold.apply([("concept", "C3")]) is False and cold.is_open is False
    cold.close()


def test_a_second_run_with_unchanged_records_does_not_rebuild(
    world: World, tmp_path: Path, engine: str
) -> None:
    first = graph_store(world, tmp_path / "local", engine)
    first.rebuild()
    first.close()
    second = graph_store(world, tmp_path / "local", engine)
    try:
        assert second.counts() == first_counts(world)
        stamps = json.loads((tmp_path / "local" / "graph" / f"{engine}.json").read_text())
        assert stamps["state"] == "ready" and stamps["engine"] == engine
        assert stamps["schema"] == GRAPH_SCHEMA
    finally:
        second.close()


def first_counts(world: World) -> tuple[int, int]:
    graph = project_all(world.repos.store)
    return graph.counts()


def test_a_crash_during_a_rebuild_leaves_a_graph_that_is_rebuilt(
    world: World, tmp_path: Path, engine: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    broken = graph_store(world, tmp_path / "local", engine)
    broken.rebuild()

    def boom(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("crash")

    monkeypatch.setattr("telcontar.core.graph.store.project_all", boom)
    with pytest.raises(RuntimeError):
        broken.rebuild()
    broken.close()
    monkeypatch.undo()
    again = graph_store(world, tmp_path / "local", engine)
    try:
        assert again.counts() == first_counts(world)  # the file said "building": rebuilt
    finally:
        again.close()


def test_a_query_returns_plain_nodes_relationships_and_paths(store: GraphStore) -> None:
    columns, rows = store.run(
        "MATCH (p:Person {id: $id})-[r:LEADS]->(c:Concept) RETURN p, r, c.name AS name",
        {"id": "person:ada"},
    )
    assert columns == ["p", "r", "name"]
    person, rel, name = rows[0]
    assert person["_type"] == "node" and person["label"] == "Person"
    assert person["properties"]["name"] == "Ada"
    assert rel["_type"] == "relationship" and rel["label"] == "LEADS"
    assert rel["properties"]["src"] == "person:ada" and rel["properties"]["dst"] == "C1"
    assert name == "Work package 7"
    _, paths = store.run("MATCH p = (a:Person {id: 'person:ada'})-[*1..2]->(b:Concept) RETURN p")
    assert paths[0][0]["_type"] == "path" and paths[0][0]["nodes"][0]["label"] == "Person"


def test_several_relations_may_join_the_same_two_nodes(world: World, store: GraphStore) -> None:
    store.rebuild()
    for number in (1, 2):
        graph_record(
            world.repos,
            "relation",
            f"RELATED|{number}|C1|C3",
            type="RELATED",
            **{"from": "C1"},
            to="C3",
            role=f"r{number}",
            status="proposed",
        )
    graph_record(world.repos, "concept", "C3", pref_label="Other", status="proposed")
    world.repos.store.flush()
    assert store.apply(
        [("concept", "C3"), ("relation", "RELATED|1|C1|C3"), ("relation", "RELATED|2|C1|C3")]
    )
    _, rows = store.run(
        "MATCH (:Concept {id: 'C1'})-[r:RELATED]->(:Concept {id: 'C3'}) RETURN r.role"
    )
    assert sorted(row[0] for row in rows) == ["r1", "r2"]


def test_limit_timeout_and_errors(store: GraphStore) -> None:
    _, rows = store.run("MATCH (n) RETURN n.id", limit=3)
    assert len(rows) == 3
    with pytest.raises(Exception, match=r"(?i)syntax|parse|expected|error|invalid|mismatched"):
        store.run("THIS IS NOT CYPHER")
    assert store.run("RETURN 1 AS one")[1] == [[1]]  # the engine still works after an error


def test_explain_classifies_a_statement_without_running_it(store: GraphStore) -> None:
    if store._engine_name() != "relate":
        assert store.explain("MATCH (n) RETURN n") is None
        return
    before = store.counts()
    assert store.explain("MATCH (n) RETURN n") == "r"
    assert store.explain("CREATE (n:Concept {id: 'zz'})") in {"w", "rw"}
    assert store.explain("MATCH (n:Concept) DETACH DELETE n") in {"w", "rw"}
    assert store.counts() == before


def test_every_call_runs_on_one_thread(store: GraphStore) -> None:
    threads: set[str] = set()
    original = store._call

    def spy(work):  # type: ignore[no-untyped-def]
        def wrapped():  # type: ignore[no-untyped-def]
            threads.add(threading.current_thread().name)
            return work()

        return original(wrapped)

    store._call = spy  # type: ignore[method-assign]
    store.rebuild()
    store.counts()
    store.run("RETURN 1")
    assert len(threads) == 1 and next(iter(threads)).startswith("graph")


def test_the_store_never_reads_the_home_folder(world: World, tmp_path: Path, engine: str) -> None:
    home = tmp_path / "empty-home"
    home.mkdir()
    code = (
        "import sys\n"
        "from pathlib import Path\n"
        "from telcontar.core.graph.store import make_engine\n"
        "e = make_engine(sys.argv[1]); e.open(Path(sys.argv[2])); e.reset()\n"
        "e.create_nodes('Concept', [dict(id='a', name='A', alt=None, kind=None, date=None,"
        " status='proposed', validity=None, detail=None)])\n"
        "print(e.counts()); e.close()\n"
    )
    env = {
        **os.environ,
        "HOME": str(home),
        "USERPROFILE": str(home),
        "APPDATA": str(home),
        "LOCALAPPDATA": str(home),
        "XDG_DATA_HOME": str(home),
        "XDG_CONFIG_HOME": str(home),
        "XDG_CACHE_HOME": str(home),
    }
    done = subprocess.run(
        [sys.executable, "-I", "-c", code, engine, str(tmp_path / "engine")],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert "(1, 0)" in done.stdout
    assert list(home.iterdir()) == []  # nothing was written under the fake home
