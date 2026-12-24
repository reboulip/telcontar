"""The path list and Mermaid views: shape, limits, and hostile labels."""

from __future__ import annotations

import re

from telcontar.core.graph.render import MAX_LABEL, MAX_NODES, to_mermaid, to_path_list

NODES = [("a", "Person", "Ada"), ("b", "Concept", "Work package 7"), ("c", "Document", "plan.xlsx")]
RELS = [("a", "LEADS", "b"), ("c", "ABOUT", "b")]


def test_a_path_is_one_line_and_without_paths_each_relation_is() -> None:
    paths = [(["a", "b"], ["LEADS"])]
    assert to_path_list(NODES, RELS, paths) == "Ada -[LEADS]-> Work package 7"
    assert to_path_list(NODES, RELS, []) == (
        "Ada -[LEADS]-> Work package 7\nplan.xlsx -[ABOUT]-> Work package 7"
    )


def test_an_unknown_edge_name_is_not_written() -> None:
    assert to_path_list(NODES, [("a", "DROP TABLE", "b")], []) == "Ada -[REL]-> Work package 7"
    assert "-->|REL|" in to_mermaid(NODES, [("a", "x\nclick a href", "b")])


def test_mermaid_has_plain_ids_quoted_labels_and_the_edges_between_kept_nodes() -> None:
    text = to_mermaid(NODES, RELS)
    assert text.splitlines()[0] == "graph LR"
    assert (
        '  n0["Person Ada"]' in text
        and "  n0 -->|LEADS| n1" in text
        and "  n2 -->|ABOUT| n1" in text
    )


def test_a_hostile_label_cannot_break_out_of_its_quotes() -> None:
    evil = 'x"]\n  click n0 href "http://evil" \n%%{init: {}}%% style n0 fill:#f00 <script>(1)</script>'
    text = to_mermaid([("a", "Document", evil), ("b", "Concept", "ok")], [("a", "ABOUT", "b")])
    for line in text.splitlines()[1:]:
        assert re.fullmatch(r'  n\d\["[^"\[\]\n]*"\]|  n\d -->\|[A-Z_]+\| n\d', line), line
    assert "%%{" not in text and "<" not in text and "{" not in text
    path = to_path_list([("a", "Document", evil)], [], [(["a"], [])])
    assert "\n" not in path and '"' not in path and "<" not in path


def test_labels_are_cut_and_the_node_count_is_capped() -> None:
    long = to_mermaid([("a", "Concept", "w" * 500)], [])
    assert len(long.splitlines()[1]) < MAX_LABEL + 30
    many = [(f"id{i}", "Concept", f"c{i}") for i in range(MAX_NODES + 5)]
    text = to_mermaid(many, [("id0", "RELATED", f"id{MAX_NODES + 1}")])
    assert text.count('["') == MAX_NODES and "5 more nodes not shown" in text and "-->" not in text
    assert to_path_list(many, [("id0", "RELATED", "id1")] * 1, []).count("\n") == 0
