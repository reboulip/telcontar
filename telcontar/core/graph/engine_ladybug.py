"""The fallback engine: LadybugDB 0.23.0, a typed property graph with Cypher.

No extension is loaded (no ``fts``): entry points come from ``state.db``. Rows load by ``UNWIND``
parameter batches, not ``COPY``. A parameter list needs one type per field, so a missing string
travels as ``''`` and is mapped back to NULL with ``CASE``. The relation tables declare every
``(from, to)`` pair of the ontology, and a relation is keyed on its ``id`` so that several
relations may join the same two nodes.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

import ladybug as lb

from telcontar.core.graph.engine import chunks
from telcontar.core.graph.ontology import EDGE_COLUMNS, NODE_COLUMNS, NODE_LABELS, REL_TYPES
from telcontar.core.graph.projection import RelKey, Row

# shortcut: 256 MiB. Measured on sirh-M (AI7): 128 MiB changes nothing (peak RSS 657 vs 648 MB), so the pool is not what drives memory.
BUFFER_POOL = 256 * 1024 * 1024
_NUMERIC = {"confidence"}
_AFTER_QUERY_TIMEOUT_MS = 600_000


def _nullable(column: str) -> str:
    return f"CASE WHEN r.{column} = '' THEN NULL ELSE r.{column} END"


def _value(column: str) -> str:
    return f"r.{column}" if column in _NUMERIC else _nullable(column)


_NODE_MAP = ", ".join(f"{c}: {_value(c)}" for c in NODE_COLUMNS)
_NODE_SET = ", ".join(f"n.{c} = {_value(c)}" for c in NODE_COLUMNS[1:])
_EDGE_MAP = ", ".join(f"{c}: {_value(c)}" for c in EDGE_COLUMNS)
_EDGE_SET = ", ".join(f"e.{c} = {_value(c)}" for c in EDGE_COLUMNS[1:])


def _wire(rows: Sequence[Row]) -> list[Row]:
    return [{k: ("" if v is None else v) for k, v in row.items()} for row in rows]


def plain(value: Any) -> Any:
    """A query value as plain Python: a node, relationship or path becomes a dict."""
    if isinstance(value, dict):
        if "_NODES" in value:
            return {
                "_type": "path",
                "nodes": [plain(node) for node in value["_NODES"]],
                "relationships": [plain(rel) for rel in value["_RELS"]],
            }
        if "_LABEL" in value:
            properties = {k: v for k, v in value.items() if not k.startswith("_")}
            kind = "relationship" if "_SRC" in value else "node"
            return {"_type": kind, "label": value["_LABEL"], "properties": properties}
        return {key: plain(item) for key, item in value.items()}
    if isinstance(value, list):
        return [plain(item) for item in value]
    return value


class LadybugEngine:
    name = "ladybug"

    def __init__(self) -> None:
        self.db: lb.Database
        self.conn: lb.Connection

    def open(self, directory: Path) -> None:
        directory.mkdir(parents=True, exist_ok=True)
        self.db = lb.Database(
            str(directory / "graph.lbdb"), buffer_pool_size=BUFFER_POOL, max_num_threads=2
        )
        self.conn = lb.Connection(self.db)

    def close(self) -> None:
        self.conn.close()
        self.db.close()

    def version(self) -> str:
        return str(lb.__version__)

    def _query(self, query: str, params: dict[str, Any] | None = None) -> lb.QueryResult:
        result = self.conn.execute(query, params or {})
        assert not isinstance(result, list)  # one statement per call (the checker enforces it)
        return result

    def _exec(self, query: str, params: dict[str, Any] | None = None) -> list[list[Any]]:
        result = self._query(query, params)
        rows: list[list[Any]] = []
        while result.has_next():
            rows.append(list(result.get_next()))
        result.close()
        return rows

    def reset(self) -> None:
        for rel in REL_TYPES:
            self._exec(f"DROP TABLE IF EXISTS {rel}")
        for label in NODE_LABELS:
            self._exec(f"DROP TABLE IF EXISTS {label}")
        columns = ", ".join(f"{c} STRING" for c in NODE_COLUMNS[1:])
        for label in NODE_LABELS:
            self._exec(f"CREATE NODE TABLE {label}(id STRING PRIMARY KEY, {columns})")
        props = ", ".join(f"{c} {'DOUBLE' if c in _NUMERIC else 'STRING'}" for c in EDGE_COLUMNS)
        for rel, pairs in REL_TYPES.items():
            ends = ", ".join(f"FROM {src} TO {dst}" for src, dst in pairs)
            self._exec(f"CREATE REL TABLE {rel}({ends}, {props})")

    def create_nodes(self, label: str, rows: Sequence[Row]) -> None:
        for part in chunks(rows):
            self._exec(
                f"UNWIND $rows AS r CREATE (n:{label} {{{_NODE_MAP}}})", {"rows": _wire(part)}
            )

    def create_rels(self, key: RelKey, rows: Sequence[Row]) -> None:
        rel, src, dst = key
        for part in chunks(rows):
            self._exec(
                f"UNWIND $rows AS r MATCH (a:{src} {{id: r.src}}), (b:{dst} {{id: r.dst}}) "
                f"CREATE (a)-[:{rel} {{{_EDGE_MAP}}}]->(b)",
                {"rows": _wire(part)},
            )

    def upsert_nodes(self, label: str, rows: Sequence[Row]) -> None:
        self._exec(
            f"UNWIND $rows AS r MERGE (n:{label} {{id: r.id}}) "
            f"ON CREATE SET {_NODE_SET} ON MATCH SET {_NODE_SET}",
            {"rows": _wire(rows)},
        )

    def upsert_rels(self, key: RelKey, rows: Sequence[Row]) -> None:
        rel, src, dst = key
        self._exec(
            f"UNWIND $rows AS r MATCH (a:{src} {{id: r.src}}), (b:{dst} {{id: r.dst}}) "
            f"MERGE (a)-[e:{rel} {{id: r.id}}]->(b) "
            f"ON CREATE SET {_EDGE_SET} ON MATCH SET {_EDGE_SET}",
            {"rows": _wire(rows)},
        )

    def delete_rels_starting(self, prefix: str) -> None:
        self._exec("MATCH ()-[r]->() WHERE r.id STARTS WITH $p DELETE r", {"p": prefix})

    def flush(self) -> None:
        self._exec("CHECKPOINT")

    def run(
        self, cypher: str, params: dict[str, Any], timeout: float | None, limit: int | None
    ) -> tuple[list[str], list[list[Any]]]:
        self.conn.set_query_timeout(int(timeout * 1000) if timeout else _AFTER_QUERY_TIMEOUT_MS)
        try:
            result = self._query(cypher, params)
            columns = list(result.get_column_names())
            rows: list[list[Any]] = []
            while result.has_next() and (limit is None or len(rows) < limit):
                rows.append([plain(item) for item in result.get_next()])
            result.close()
            return columns, rows
        finally:
            self.conn.set_query_timeout(_AFTER_QUERY_TIMEOUT_MS)

    def explain(self, cypher: str) -> str | None:
        return None  # LadybugDB cannot classify a statement without running it

    def counts(self) -> tuple[int, int]:
        nodes = self._exec("MATCH (n) RETURN count(*)")[0][0]
        edges = self._exec("MATCH ()-[r]->() RETURN count(*)")[0][0]
        return nodes, edges

    def dump(self) -> tuple[list[tuple[Any, ...]], list[tuple[Any, ...]]]:
        nodes = self._exec(
            "MATCH (n) RETURN label(n), " + ", ".join(f"n.{c}" for c in NODE_COLUMNS)
        )
        edges = self._exec(
            "MATCH (a)-[r]->(b) RETURN label(r), " + ", ".join(f"r.{c}" for c in EDGE_COLUMNS)
        )
        return (
            sorted((tuple(row) for row in nodes), key=repr),
            sorted((tuple(row) for row in edges), key=repr),
        )
