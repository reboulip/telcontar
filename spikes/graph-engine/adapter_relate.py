"""Candidate engine: Relate (Neo4j Labs), an in-memory property graph queried with Cypher.

A Relate handle is thread-affine in Python: only the thread that opened it may use it, and a
directory has one writable handle per machine. Every engine call therefore runs on one engine
thread owned by the adapter, which is the shape the daemon would take: callers on any thread
submit work, and reads queue behind writes.
"""

from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import relate
from common import PATH_DEPTH, ROW_LIMIT, SEARCH_LIMIT, chunks
from projection import EDGE_COLUMNS, NODE_COLUMNS, NODE_LABELS, SEARCH_LABELS, Projection

BULK_BATCH = 5000
_PROPS = EDGE_COLUMNS[2:]
_ACTIVE = "r.valid_to IS NULL AND r.status <> 'rejected'"
_SEARCH = "|".join(SEARCH_LABELS)


class RelateAdapter:
    name = "relate"

    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self.path = directory / "graph"
        self.db: relate.Database
        self._engine: ThreadPoolExecutor | None = None
        self._owner = True

    # --- lifecycle ---
    def _call(self, fn, *args):
        assert self._engine is not None
        return self._engine.submit(fn, *args).result()

    def open(self, read_only: bool = False, durability: str | None = None) -> None:
        self._engine = ThreadPoolExecutor(max_workers=1, thread_name_prefix="relate")
        self._owner = True

        def _open() -> None:
            # Open-time settings are read from the environment.
            if durability:
                os.environ["RELATE_DURABILITY_MODE"] = durability
            try:
                self.db = relate.Database(str(self.path), read_only=read_only)
            finally:
                os.environ.pop("RELATE_DURABILITY_MODE", None)

        self._call(_open)

    def close(self) -> None:
        if not self._owner:
            return
        self._call(self.db.close)
        assert self._engine is not None
        self._engine.shutdown()
        self._engine = None

    def reader(self) -> RelateAdapter:
        """Same engine thread: work from another thread queues on it."""
        other = RelateAdapter(self.directory)
        other.db = self.db
        other._engine = self._engine
        other._owner = False
        return other

    def _rows(self, query: str, params: dict | None = None) -> list[dict]:
        return self._call(lambda: self.db.execute(query, params or {}).data)

    def _exec(self, query: str, params: dict | None = None) -> None:
        def run() -> None:
            # The result must be dropped on the engine thread too.
            self.db.execute(query, params or {})

        self._call(run)

    def set_timeout(self, seconds: float | None) -> None:
        self._call(self.db.set_statement_timeout, seconds)

    def _schema(self) -> None:
        for label in NODE_LABELS:
            self._exec(f"CREATE INDEX idx_{label}_id IF NOT EXISTS FOR (n:{label}) ON (n.id)")

    def _search_index(self) -> None:
        # One index over every entry-point label; the folding analyzer drops accents.
        self._exec(
            f"CREATE FULLTEXT INDEX search IF NOT EXISTS FOR (n:{_SEARCH}) ON EACH [n.label, n.alt] "
            "OPTIONS {indexConfig: {`fulltext.analyzer`: 'standard-folding'}}"
        )

    def _load_nodes(self, projection: Projection, batch: int) -> None:
        assigns = ", ".join(f"{c}: r.{c}" for c in NODE_COLUMNS)
        for label, rows in projection.nodes.items():
            for part in chunks(rows, batch):
                values = [dict(zip(NODE_COLUMNS, row)) for row in part]
                self._exec(f"UNWIND $rows AS r CREATE (n:{label} {{{assigns}}})", {"rows": values})

    def create(self, projection: Projection, workdir: Path) -> None:
        """Bulk rebuild: large batches, durability relaxed to checkpoints (rebuildable store)."""
        self.directory.mkdir(parents=True, exist_ok=True)
        self.open(durability="snapshot")
        self._schema()
        self._load_nodes(projection, BULK_BATCH)
        props = ", ".join(f"{c}: r.{c}" for c in _PROPS)
        for (rel, src, dst), rows in projection.edges.items():
            for part in chunks(rows, BULK_BATCH):
                values = [dict(zip(EDGE_COLUMNS, row)) for row in part]
                self._exec(
                    f"UNWIND $rows AS r MATCH (a:{src} {{id: r.src}}), (b:{dst} {{id: r.dst}}) "
                    f"CREATE (a)-[:{rel} {{{props}}}]->(b)",
                    {"rows": values},
                )
        self._search_index()
        self._call(self.db.flush)
        self.close()

    def create_incremental(self, projection: Projection, batch: int) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        self.open()
        self._schema()
        self._load_nodes(projection, batch)
        for key, rows in projection.edges.items():
            for part in chunks(rows, batch):
                self.upsert(key, part)
        self._search_index()
        self.close()

    # --- queries ---
    def neighbourhood(self, node_id: str, depth: int) -> list[tuple[str, int]]:
        label = {"c": "Concept", "wp": "Concept"}[node_id.split(":", 1)[0]]
        rows = self._rows(
            f"MATCH p = ANY SHORTEST (a:{label} {{id: $id}})-[]-{{1,{int(depth)}}}(n) "
            "WHERE n.id <> $id "
            f"RETURN n.id AS id, length(p) AS d ORDER BY d, id LIMIT {ROW_LIMIT}",
            {"id": node_id},
        )
        return [(row["id"], row["d"]) for row in rows]

    def shortest_path(self, person: str, ku: str) -> int | None:
        rows = self._rows(
            f"MATCH p = shortestPath((a:Person {{id: $p}})-[*1..{PATH_DEPTH}]-"
            "(b:KnowledgeUnit {id: $k})) RETURN length(p) AS d",
            {"p": person, "k": ku},
        )
        return rows[0]["d"] if rows else None

    def superseded_chain(self, document: str) -> list[tuple[str, int]]:
        rows = self._rows(
            "MATCH p = ANY SHORTEST (a:Document {id: $id})-[:SUPERSEDES]->{1,10}(b:Document) "
            "RETURN b.id AS id, length(p) AS d ORDER BY d, id",
            {"id": document},
        )
        return [(row["id"], row["d"]) for row in rows]

    def search(self, text: str) -> list[str]:
        rows = self._rows(
            "CALL db.index.fulltext.queryNodes('search', $q) YIELD node, score "
            f"RETURN node.id AS id, score ORDER BY score DESC, id LIMIT {SEARCH_LIMIT}",
            {"q": text},
        )
        return [row["id"] for row in rows]

    def current_leads(self, work_package: str) -> list[str]:
        rows = self._rows(
            "MATCH (p:Person)-[r:LEADS]->(w:Concept {id: $id}) "
            f"WHERE {_ACTIVE} RETURN p.id AS id ORDER BY id",
            {"id": work_package},
        )
        return [row["id"] for row in rows]

    def current_folder(self, folder: str) -> list[str]:
        rows = self._rows(
            "MATCH (d:Document)-[r:LOCATED_IN]->(f:Folder {id: $id}) "
            f"WHERE {_ACTIVE} RETURN d.id AS id ORDER BY id LIMIT {ROW_LIMIT}",
            {"id": folder},
        )
        return [row["id"] for row in rows]

    def doc_context(self, document: str) -> list[tuple[str, str]]:
        rows = self._rows(
            f"""
            MATCH (d:Document {{id: $id}})-[r]-(n) WHERE {_ACTIVE}
            RETURN type(r) AS rel, n.id AS other
            UNION
            MATCH (d:Document {{id: $id}})<-[p:PART_OF]-(f:Fragment)<-[r:MENTIONED_IN]-(n)
            WHERE p.valid_to IS NULL AND p.status <> 'rejected' AND {_ACTIVE}
            RETURN type(r) AS rel, n.id AS other
            UNION
            MATCH (d:Document {{id: $id}})<-[p:PART_OF]-(f:Fragment)<-[r:EXTRACTED_FROM]-(n)
            WHERE p.valid_to IS NULL AND p.status <> 'rejected' AND {_ACTIVE}
            RETURN type(r) AS rel, n.id AS other
            """,
            {"id": document},
        )
        return sorted({(row["rel"], row["other"]) for row in rows})[:ROW_LIMIT]

    def who_decided(self, concept: str) -> list[tuple]:
        rows = self._rows(
            "MATCH (c:Concept {id: $id})<-[:ABOUT]-(k:KnowledgeUnit)-[:DECIDED_BY]->(p:Person), "
            "(k)-[:EXTRACTED_FROM]->(f:Fragment)-[:PART_OF]->(doc:Document) "
            "WHERE k.kind = 'decision' AND k.status = 'in_force' "
            "RETURN p.id AS p, k.id AS k, k.date AS day, f.id AS f, doc.id AS doc "
            f"ORDER BY day DESC, k LIMIT {ROW_LIMIT}",
            {"id": concept},
        )
        return [(r["p"], r["k"], r["day"], r["f"], r["doc"]) for r in rows]

    def edge_list(self) -> list[tuple[str, str]]:
        return [
            (r["a"], r["b"]) for r in self._rows("MATCH (a)-[]->(b) RETURN a.id AS a, b.id AS b")
        ]

    # --- writes ---
    def upsert(self, key: tuple[str, str, str], rows: list[tuple]) -> None:
        rel, src, dst = key
        values = [dict(zip(EDGE_COLUMNS, row)) for row in rows]
        assigns = ", ".join(f"e.{c} = r.{c}" for c in _PROPS)
        self._exec(
            f"UNWIND $rows AS r MATCH (a:{src} {{id: r.src}}), (b:{dst} {{id: r.dst}}) "
            f"MERGE (a)-[e:{rel}]->(b) SET {assigns}",
            {"rows": values},
        )

    def add_node(self, label: str, row: tuple) -> None:
        assigns = ", ".join(f"{c}: ${c}" for c in NODE_COLUMNS)
        self._exec(f"CREATE (n:{label} {{{assigns}}})", dict(zip(NODE_COLUMNS, row)))

    def refresh_search(self) -> None:
        self._exec("CALL db.index.fulltext.awaitEventuallyConsistentIndexRefresh()")

    def dump(self) -> tuple[list, list]:
        nodes = self._rows("MATCH (n) RETURN n.id AS a, n.label AS b, n.alt AS c, n.status AS d")
        edges = self._rows(
            "MATCH (a)-[r]->(b) RETURN type(r) AS t, a.id AS a, b.id AS b, r.evidence AS e, "
            "r.valid_from AS f, r.valid_to AS v, r.status AS s, r.role AS o"
        )
        return [list(r.values()) for r in nodes], [list(r.values()) for r in edges]

    def counts(self) -> tuple[int, int]:
        return self._call(lambda: (self.db.node_count(), self.db.relationship_count()))
