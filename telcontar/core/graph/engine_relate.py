"""The default engine: Relate 1.5.0, an in-memory property graph with Neo4j Cypher.

The handle is writable and thread-affine: the store calls every method on one thread. The
read-only boundary is not the handle but the allow-list checker plus ``explain`` (a read-only
handle does not see a later write, and a daemon writes). No full-text index: entry points come
from ``state.db``. Open-time settings are left at their defaults, so the process environment is
never touched.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

import relate

from telcontar.core.graph.engine import chunks
from telcontar.core.graph.ontology import EDGE_COLUMNS, NODE_COLUMNS, NODE_LABELS
from telcontar.core.graph.projection import RelKey, Row

_NODE_SET = ", ".join(f"n.{c} = r.{c}" for c in NODE_COLUMNS[1:])
_NODE_MAP = ", ".join(f"{c}: r.{c}" for c in NODE_COLUMNS)
_EDGE_SET = ", ".join(f"e.{c} = r.{c}" for c in EDGE_COLUMNS[1:])
_EDGE_MAP = ", ".join(f"{c}: r.{c}" for c in EDGE_COLUMNS)


def plain(value: Any) -> Any:
    """A query value as plain Python: a node, relationship or path becomes a dict."""
    if hasattr(value, "relationships") and hasattr(value, "nodes"):
        return {
            "_type": "path",
            "nodes": [plain(node) for node in value.nodes],
            "relationships": [plain(rel) for rel in value.relationships],
        }
    if hasattr(value, "labels") and hasattr(value, "properties"):
        return {"_type": "node", "label": value.labels[0], "properties": dict(value.properties)}
    if hasattr(value, "start_node") and hasattr(value, "properties"):
        return {"_type": "relationship", "label": value.type, "properties": dict(value.properties)}
    if isinstance(value, list):
        return [plain(item) for item in value]
    if isinstance(value, dict):
        return {key: plain(item) for key, item in value.items()}
    return value


class RelateEngine:
    name = "relate"

    def __init__(self) -> None:
        self.db: relate.Database

    def open(self, directory: Path) -> None:
        directory.mkdir(parents=True, exist_ok=True)
        self.db = relate.Database(str(directory / "graph"))
        for label in NODE_LABELS:
            self._exec(f"CREATE INDEX idx_{label}_id IF NOT EXISTS FOR (n:{label}) ON (n.id)")

    def close(self) -> None:
        self.db.close()

    def version(self) -> str:
        return str(relate.__version__)

    def _exec(self, query: str, params: dict[str, Any] | None = None) -> None:
        self.db.execute(query, params or {})  # the result is dropped on this thread too

    def reset(self) -> None:
        self._exec("MATCH (n) DETACH DELETE n")

    def create_nodes(self, label: str, rows: Sequence[Row]) -> None:
        for part in chunks(rows):
            self._exec(
                f"UNWIND $rows AS r CREATE (n:{label} {{{_NODE_MAP}}})", {"rows": list(part)}
            )

    def create_rels(self, key: RelKey, rows: Sequence[Row]) -> None:
        rel, src, dst = key
        for part in chunks(rows):
            self._exec(
                f"UNWIND $rows AS r MATCH (a:{src} {{id: r.src}}), (b:{dst} {{id: r.dst}}) "
                f"CREATE (a)-[:{rel} {{{_EDGE_MAP}}}]->(b)",
                {"rows": list(part)},
            )

    def upsert_nodes(self, label: str, rows: Sequence[Row]) -> None:
        self._exec(
            f"UNWIND $rows AS r MERGE (n:{label} {{id: r.id}}) SET {_NODE_SET}",
            {"rows": list(rows)},
        )

    def upsert_rels(self, key: RelKey, rows: Sequence[Row]) -> None:
        rel, src, dst = key
        self._exec(
            f"UNWIND $rows AS r MATCH (a:{src} {{id: r.src}}), (b:{dst} {{id: r.dst}}) "
            f"MERGE (a)-[e:{rel} {{id: r.id}}]->(b) SET {_EDGE_SET}",
            {"rows": list(rows)},
        )

    def delete_rels_starting(self, prefix: str) -> None:
        self._exec("MATCH ()-[r]->() WHERE r.id STARTS WITH $p DELETE r", {"p": prefix})

    def flush(self) -> None:
        self.db.flush()

    def run(
        self, cypher: str, params: dict[str, Any], timeout: float | None, limit: int | None
    ) -> tuple[list[str], list[list[Any]]]:
        self.db.set_statement_timeout(timeout)
        try:
            result = self.db.execute(cypher, params)
            rows = result.data if limit is None else result.data[:limit]
            columns = list(rows[0]) if rows else list(getattr(result, "columns", []) or [])
            return columns, [[plain(row[column]) for column in columns] for row in rows]
        finally:
            self.db.set_statement_timeout(None)

    def explain(self, cypher: str) -> str | None:
        return str(self.db.execute("EXPLAIN " + cypher, {}).query_type)

    def counts(self) -> tuple[int, int]:
        return self.db.node_count(), self.db.relationship_count()

    def dump(self) -> tuple[list[tuple[Any, ...]], list[tuple[Any, ...]]]:
        nodes = self.db.execute(
            "MATCH (n) RETURN labels(n)[0] AS label, "
            + ", ".join(f"n.{c} AS {c}" for c in NODE_COLUMNS)
        ).data
        edges = self.db.execute(
            "MATCH (a)-[r]->(b) RETURN type(r) AS label, "
            + ", ".join(f"r.{c} AS {c}" for c in EDGE_COLUMNS)
        ).data
        return (
            sorted((tuple(row.values()) for row in nodes), key=repr),
            sorted((tuple(row.values()) for row in edges), key=repr),
        )
