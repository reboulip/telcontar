"""Two plain-text views of a query's subgraph, for a runtime that cannot draw one.

Pure functions over plain tuples. The labels come from documents, so both views treat them as
hostile: control characters and everything Mermaid or Markdown could read as syntax are removed, a
label is cut at 40 characters, and the edge names come from the ontology list only.

* path list: one line per path (``A -[ABOUT]-> B``); with no path, one line per relation;
* Mermaid: ``graph LR`` with ids ``n0..nN``, quoted labels, at most 50 nodes. No ``click``, ``href``,
  ``style``, ``classDef`` or ``%%{init}`` is ever written.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from telcontar.core.graph.ontology import REL_TYPES

MAX_NODES = 50
MAX_LABEL = 40
MAX_LINES = 60
_STRIP = re.compile(r"[\x00-\x1f\x7f\"'`\[\](){}<>|#;&\\%*_~=:]")

Node = tuple[str, str, str]  # (id, graph label, name)
Rel = tuple[str, str, str]  # (src id, type, dst id)
Path = tuple[Sequence[str], Sequence[str]]  # (node ids, relation types)


def clean(text: str) -> str:
    line = " ".join(_STRIP.sub(" ", text).split())
    return line if len(line) <= MAX_LABEL else line[: MAX_LABEL - 1] + "…"


def _edge(rel_type: str) -> str:
    return rel_type if rel_type in REL_TYPES else "REL"


def _name(nodes: dict[str, Node], node_id: str) -> str:
    found = nodes.get(node_id)
    shown = clean(found[2]) if found and found[2] else ""
    return shown or clean(node_id) or "?"


def to_path_list(nodes: Sequence[Node], relations: Sequence[Rel], paths: Sequence[Path]) -> str:
    """One line per path, else one per relation; ``(+N more)`` when it was cut."""
    by_id = {n[0]: n for n in nodes}
    lines = []
    for ids, types in paths:
        parts = [_name(by_id, ids[0])] if ids else []
        for rel_type, node_id in zip(types, ids[1:], strict=False):
            parts.append(f"-[{_edge(rel_type)}]-> {_name(by_id, node_id)}")
        lines.append(" ".join(parts))
    if not lines:
        lines = [f"{_name(by_id, s)} -[{_edge(t)}]-> {_name(by_id, d)}" for s, t, d in relations]
    lines = list(dict.fromkeys(lines))
    shown = lines[:MAX_LINES]
    if len(lines) > len(shown):
        shown.append(f"(+{len(lines) - len(shown)} more)")
    return "\n".join(shown)


def to_mermaid(nodes: Sequence[Node], relations: Sequence[Rel]) -> str:
    """A ``graph LR`` text. Nodes past the 50th, and the relations that touch them, are left out."""
    kept = list(nodes[:MAX_NODES])
    index = {n[0]: f"n{i}" for i, n in enumerate(kept)}
    lines = ["graph LR"]
    for node_id, label, name in kept:
        shown = clean(name) or clean(node_id) or "?"
        lines.append(f'  {index[node_id]}["{clean(label)} {shown}"]')
    for src, rel_type, dst in relations:
        if src in index and dst in index:
            lines.append(f"  {index[src]} -->|{_edge(rel_type)}| {index[dst]}")
    if len(nodes) > len(kept):
        lines.append(f"  %% {len(nodes) - len(kept)} more nodes not shown")
    return "\n".join(lines)
