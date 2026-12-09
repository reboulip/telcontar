"""The projection of records to graph rows: pure, no engine."""

from __future__ import annotations

from pathlib import Path

from telcontar.core.graph.ontology import EDGE_COLUMNS, NODE_COLUMNS, REL_TYPES
from telcontar.core.graph.projection import Lookup, node_of, project_all, relation_rows
from tests.support.graph import World, add_knowledge, graph_record, make_world


def rows_by_id(projection, label: str) -> dict[str, dict]:  # type: ignore[no-untyped-def]
    return {row["id"]: row for row in projection.nodes.get(label, [])}


def rels_by_id(projection, rel_type: str) -> dict[str, dict]:  # type: ignore[no-untyped-def]
    return {
        row["id"]: row
        for key, rows in projection.rels.items()
        if key[0] == rel_type
        for row in rows
    }


def world_with_knowledge(tmp_path: Path) -> World:
    world = make_world(tmp_path / "base")
    add_knowledge(world)
    return world


def test_documents_fragments_and_folders_come_from_the_doc_family(tmp_path: Path) -> None:
    world = make_world(tmp_path / "base")
    graph = project_all(world.repos.store)
    docs = rows_by_id(graph, "Document")
    assert len(docs) == 3
    charter = docs[world.docs["charter"]]
    assert charter["name"] == "charter.docx" and charter["detail"] == "project/charter.docx"
    assert charter["status"] == "present"
    assert set(rows_by_id(graph, "Folder")) == {"project", "archive"}
    assert len(rows_by_id(graph, "Fragment")) == 3
    part_of = rels_by_id(graph, "PART_OF")
    assert len(part_of) == 3
    located = rels_by_id(graph, "LOCATED_IN")
    assert {row["dst"] for row in located.values()} == {"project", "archive"}


def test_a_missing_document_stays_a_node_and_owns_no_fragment_link(tmp_path: Path) -> None:
    world = make_world(tmp_path / "base")
    world.repos.docs.mark_missing(world.docs["charter"], scan="01JD0000000000000000000002")
    graph = project_all(world.repos.store)
    assert rows_by_id(graph, "Document")[world.docs["charter"]]["status"] == "missing"
    assert [
        r for r in rels_by_id(graph, "PART_OF").values() if r["dst"] == world.docs["charter"]
    ] == []


def test_every_row_has_exactly_the_declared_columns_and_no_empty_string(tmp_path: Path) -> None:
    graph = project_all(world_with_knowledge(tmp_path).repos.store)
    for rows in graph.nodes.values():
        for row in rows:
            assert tuple(row) == NODE_COLUMNS and "" not in row.values()
    for key, rows in graph.rels.items():
        assert key[0] in REL_TYPES
        for row in rows:
            assert tuple(row) == EDGE_COLUMNS and "" not in row.values()
            assert isinstance(row["confidence"], float)


def test_concept_entity_event_and_ku_rows(tmp_path: Path) -> None:
    graph = project_all(world_with_knowledge(tmp_path).repos.store)
    concept = rows_by_id(graph, "Concept")["C1"]
    assert (concept["name"], concept["kind"], concept["status"]) == (
        "Work package 7",
        "work_package",
        "validated",
    )
    assert concept["alt"] == '["Lot 7","WP7"]' or concept["alt"] == '["WP7","Lot 7"]'
    assert rows_by_id(graph, "Person")["person:ada"]["alt"] == '["A. L."]'
    assert rows_by_id(graph, "Organisation")["organisation:acme"]["kind"] == "supplier"
    assert rows_by_id(graph, "Event")["1x-9"]["name"] == "Old milestone"  # migrated: sentence
    ku = rows_by_id(graph, "KnowledgeUnit")["K2"]
    assert (ku["name"], ku["validity"], ku["kind"]) == ("Use Ladybug.", "replaced", "decision")


def test_a_merged_concept_redirects_its_relations_to_the_survivor(tmp_path: Path) -> None:
    graph = project_all(world_with_knowledge(tmp_path).repos.store)
    assert rows_by_id(graph, "Concept")["C2"]["status"] == "merged"  # the record stays
    leads = rels_by_id(graph, "LEADS")["LEADS||person:ada|C2"]
    assert leads["dst"] == "C1" and leads["confidence"] == 0.9 and leads["source"] == "llm"
    about = rels_by_id(graph, "ABOUT")
    assert {r["dst"] for r in about.values() if r["src"] == "K1"} == {"C1"}


def test_a_migrated_relation_fans_out_to_every_present_document_of_the_content(
    tmp_path: Path,
) -> None:
    world = world_with_knowledge(tmp_path)
    twin = world.repos.docs.create(
        "copy/charter.docx", world.contents["charter"], scan="01JD0000000000000000000003"
    )
    graph = project_all(world.repos.store)
    authored = rels_by_id(graph, "AUTHOR_OF")
    assert {r["dst"] for r in authored.values()} == {world.docs["charter"], twin}
    one = next(iter(authored.values()))
    assert (
        one["confidence"] == 0.6 and one["producer"] == "telcontar-1.x" and one["role"] == "author"
    )


def test_a_relation_that_cannot_be_projected_is_skipped_and_counted(tmp_path: Path) -> None:
    graph = project_all(world_with_knowledge(tmp_path).repos.store)
    # the unknown type, and the migrated mention of a content no document has
    assert graph.skipped == 2
    assert "NOPE||C1|C1" not in rels_by_id(graph, "LEADS")


def test_ku_relations_and_the_contradiction(tmp_path: Path) -> None:
    world = world_with_knowledge(tmp_path)
    graph = project_all(world.repos.store)
    extracted = rels_by_id(graph, "EXTRACTED_FROM")
    assert extracted[f"EXTRACTED_FROM:K1>{world.fragments['charter:page=2']}"]["confidence"] == 0.8
    clash = rels_by_id(graph, "CONTRADICTS")["X1"]
    assert (clash["src"], clash["dst"], clash["status"]) == ("K1", "K2", "proposed")


def test_a_dangling_ku_fragment_is_skipped(tmp_path: Path) -> None:
    world = make_world(tmp_path / "base")
    graph_record(
        world.repos,
        "ku",
        "K9",
        type="fact",
        statement="x",
        status="proposed",
        provenance={"fragment": "sha256:" + "0" * 64 + "#page=9", "source": "llm", "producer": "p"},
    )
    graph = project_all(world.repos.store)
    assert rels_by_id(graph, "EXTRACTED_FROM") == {} and graph.skipped == 1


def test_node_of_and_relation_rows_are_what_the_rebuild_uses(tmp_path: Path) -> None:
    world = world_with_knowledge(tmp_path)
    store = world.repos.store
    label, row = node_of("concept", "C1", store.get("concept", "C1") or {}) or ("", {})
    assert label == "Concept" and row == rows_by_id(project_all(store), "Concept")["C1"]
    assert node_of("doc", "x", {}) is None
    rows, skipped = relation_rows(
        "relation",
        "SUPPLIES||organisation:acme|C1",
        store.get("relation", "SUPPLIES||organisation:acme|C1") or {},
        Lookup(store),
    )
    assert skipped == 0 and rows[0][0] == ("SUPPLIES", "Organisation", "Concept")


def test_a_merge_loop_does_not_hang(tmp_path: Path) -> None:
    world = make_world(tmp_path / "base")
    graph_record(world.repos, "concept", "A", pref_label="A", status="merged", merged_into="B")
    graph_record(world.repos, "concept", "B", pref_label="B", status="merged", merged_into="A")
    assert Lookup(world.repos.store).root_of("A") in {"A", "B"}
