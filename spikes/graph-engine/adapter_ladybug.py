"""Candidate engine: LadybugDB, a typed property graph queried with Cypher."""

from __future__ import annotations

from pathlib import Path

import ladybug as lb
from common import PATH_DEPTH, ROW_LIMIT, SEARCH_LIMIT, chunks, write_csv
from fetch_extensions import path_of
from projection import EDGE_COLUMNS, NODE_COLUMNS, NODE_LABELS, SEARCH_LABELS, Projection

BUFFER_POOL = 512 * 1024 * 1024
_PROPS = EDGE_COLUMNS[2:]
_ACTIVE = "r.valid_to IS NULL AND r.status <> 'rejected'"


def _edge_type(name: str) -> str:
    return "DOUBLE" if name == "confidence" else "STRING"


class LadybugAdapter:
    name = "ladybug"

    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self.path = directory / "graph.lbdb"
        self.db: lb.Database
        self.conn: lb.Connection
        self._owns_db = True

    # --- lifecycle ---
    def _connect(self) -> None:
        self.conn = lb.Connection(self.db)
        fts = path_of("ladybug/libfts.lbug_extension")
        if not fts.exists():
            raise RuntimeError(
                f"{fts.name} is missing: run fetch_extensions.py. LadybugDB publishes no "
                "extension for Windows ARM64; there, this adapter cannot search."
            )
        self.conn.execute(f"LOAD EXTENSION '{fts.as_posix()}'")

    def open(self, read_only: bool = False) -> None:
        self.db = lb.Database(
            str(self.path),
            buffer_pool_size=BUFFER_POOL,
            max_num_threads=2,
            read_only=read_only,
        )
        self._owns_db = True
        self._connect()

    def close(self) -> None:
        self.conn.close()
        if self._owns_db:
            self.db.close()

    def reader(self) -> LadybugAdapter:
        other = LadybugAdapter(self.directory)
        other.db = self.db
        other._owns_db = False
        other.conn = lb.Connection(self.db)
        return other

    def _rows(self, query: str, params: dict | None = None) -> list[list]:
        result = self.conn.execute(query, params or {})
        rows = []
        while result.has_next():
            rows.append(result.get_next())
        result.close()
        return rows

    def _schema(self, projection: Projection) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        self.open()
        columns = ", ".join(f"{c} STRING" for c in NODE_COLUMNS[1:])
        for label in NODE_LABELS:
            self.conn.execute(f"CREATE NODE TABLE {label}(id STRING PRIMARY KEY, {columns})")
        properties = ", ".join(f"{c} {_edge_type(c)}" for c in _PROPS)
        for rel, pairs in projection.rel_types().items():
            ends = ", ".join(f"FROM {src} TO {dst}" for src, dst in pairs)
            self.conn.execute(f"CREATE REL TABLE {rel}({ends}, {properties})")

    def _search_index(self) -> None:
        for label in SEARCH_LABELS:
            self.conn.execute(
                f"CALL CREATE_FTS_INDEX('{label}', 'idx_{label}', ['label', 'alt'], "
                "stemmer := 'french')"
            )

    def create(self, projection: Projection, workdir: Path) -> None:
        self._schema(projection)
        # The whole dialect, with detection off: given only ESCAPE, the loader sniffs the first
        # lines, may decide there is no quoting, and then silently shifts columns.
        options = "HEADER=false, AUTO_DETECT=false, DELIM=',', QUOTE='\"', ESCAPE='\"'"
        for label, rows in projection.nodes.items():
            staged = workdir / f"{label}.csv"
            write_csv(staged, rows)
            self.conn.execute(f"COPY {label} FROM '{staged.as_posix()}' ({options})")
        for (rel, src, dst), rows in projection.edges.items():
            staged = workdir / f"{rel}_{src}_{dst}.csv"
            write_csv(staged, rows)
            self.conn.execute(
                f"COPY {rel} FROM '{staged.as_posix()}' (from='{src}', to='{dst}', {options})"
            )
        self._search_index()
        self.conn.execute("CHECKPOINT")
        self.close()

    def create_incremental(self, projection: Projection, batch: int) -> None:
        self._schema(projection)
        assigns = ", ".join(f"{c}: r.{c}" for c in NODE_COLUMNS)
        for label, rows in projection.nodes.items():
            for part in chunks(rows, batch):
                values = [
                    {c: v if v is not None else "" for c, v in zip(NODE_COLUMNS, row)}
                    for row in part
                ]
                self.conn.execute(
                    f"UNWIND $rows AS r CREATE (n:{label} {{{assigns}}})", {"rows": values}
                )
        for key, rows in projection.edges.items():
            for part in chunks(rows, batch):
                self.upsert(key, part)
        self._search_index()
        self.conn.execute("CHECKPOINT")
        self.close()

    # --- queries ---
    def neighbourhood(self, node_id: str, depth: int) -> list[tuple[str, int]]:
        label = {"c": "Concept", "wp": "Concept"}[node_id.split(":", 1)[0]]
        rows = self._rows(
            f"MATCH (a:{label} {{id: $id}})-[e* SHORTEST 1..{int(depth)}]-(n) "
            "WHERE n.id <> $id "
            f"RETURN n.id, length(e) AS d ORDER BY d, n.id LIMIT {ROW_LIMIT}",
            {"id": node_id},
        )
        return [(row[0], row[1]) for row in rows]

    def shortest_path(self, person: str, ku: str) -> int | None:
        rows = self._rows(
            f"MATCH (a:Person {{id: $p}})-[e* SHORTEST 1..{PATH_DEPTH}]-"
            "(b:KnowledgeUnit {id: $k}) RETURN length(e)",
            {"p": person, "k": ku},
        )
        return rows[0][0] if rows else None

    def superseded_chain(self, document: str) -> list[tuple[str, int]]:
        rows = self._rows(
            "MATCH (a:Document {id: $id})-[e:SUPERSEDES* SHORTEST 1..10]->(b:Document) "
            "RETURN b.id, length(e) AS d ORDER BY d, b.id",
            {"id": document},
        )
        return [(row[0], row[1]) for row in rows]

    def search(self, text: str) -> list[str]:
        scored = []
        for label in SEARCH_LABELS:
            scored += self._rows(
                f"CALL QUERY_FTS_INDEX('{label}', 'idx_{label}', $q, TOP := {SEARCH_LIMIT}) "
                "RETURN node.id, score",
                {"q": text},
            )
        # BM25 scores from different tables are not strictly comparable.
        scored.sort(key=lambda row: (-row[1], row[0]))
        return [row[0] for row in scored[:SEARCH_LIMIT]]

    def current_leads(self, work_package: str) -> list[str]:
        rows = self._rows(
            "MATCH (p:Person)-[r:LEADS]->(w:Concept {id: $id}) "
            f"WHERE {_ACTIVE} RETURN p.id ORDER BY p.id",
            {"id": work_package},
        )
        return [row[0] for row in rows]

    def current_folder(self, folder: str) -> list[str]:
        rows = self._rows(
            "MATCH (d:Document)-[r:LOCATED_IN]->(f:Folder {id: $id}) "
            f"WHERE {_ACTIVE} RETURN d.id ORDER BY d.id LIMIT {ROW_LIMIT}",
            {"id": folder},
        )
        return [row[0] for row in rows]

    def doc_context(self, document: str) -> list[tuple[str, str]]:
        rows = self._rows(
            f"""
            MATCH (d:Document {{id: $id}})-[r]-(n) WHERE {_ACTIVE}
            RETURN label(r) AS rel, n.id AS other
            UNION
            MATCH (d:Document {{id: $id}})<-[p:PART_OF]-(f:Fragment)<-[r:MENTIONED_IN]-(n)
            WHERE p.valid_to IS NULL AND p.status <> 'rejected' AND {_ACTIVE}
            RETURN label(r) AS rel, n.id AS other
            UNION
            MATCH (d:Document {{id: $id}})<-[p:PART_OF]-(f:Fragment)<-[r:EXTRACTED_FROM]-(n)
            WHERE p.valid_to IS NULL AND p.status <> 'rejected' AND {_ACTIVE}
            RETURN label(r) AS rel, n.id AS other
            """,
            {"id": document},
        )
        return sorted({(row[0], row[1]) for row in rows})[:ROW_LIMIT]

    def who_decided(self, concept: str) -> list[tuple]:
        rows = self._rows(
            "MATCH (c:Concept {id: $id})<-[:ABOUT]-(k:KnowledgeUnit)-[:DECIDED_BY]->(p:Person), "
            "(k)-[:EXTRACTED_FROM]->(f:Fragment)-[:PART_OF]->(doc:Document) "
            "WHERE k.kind = 'decision' AND k.status = 'in_force' "
            "RETURN p.id, k.id, k.date AS day, f.id, doc.id "
            f"ORDER BY day DESC, k.id LIMIT {ROW_LIMIT}",
            {"id": concept},
        )
        return [tuple(row) for row in rows]

    def edge_list(self) -> list[tuple[str, str]]:
        return self._rows("MATCH (a)-[]->(b) RETURN a.id, b.id")

    # --- writes ---
    def upsert(self, key: tuple[str, str, str], rows: list[tuple]) -> None:
        rel, src, dst = key
        values = []
        for row in rows:
            # Parameter lists need one type per field: NULL travels as '' and is mapped back.
            value = {c: ("" if v is None else v) for c, v in zip(EDGE_COLUMNS, row)}
            values.append(value)
        assigns = ", ".join(
            f"e.{c} = r.{c}"
            if c == "confidence"
            else f"e.{c} = CASE WHEN r.{c} = '' THEN NULL ELSE r.{c} END"
            for c in _PROPS
        )
        self.conn.execute(
            f"UNWIND $rows AS r MATCH (a:{src} {{id: r.src}}), (b:{dst} {{id: r.dst}}) "
            f"MERGE (a)-[e:{rel}]->(b) ON CREATE SET {assigns} ON MATCH SET {assigns}",
            {"rows": values},
        )

    def add_node(self, label: str, row: tuple) -> None:
        assigns = ", ".join(f"{c}: ${c}" for c in NODE_COLUMNS)
        params = {c: ("" if v is None else v) for c, v in zip(NODE_COLUMNS, row)}
        self.conn.execute(f"CREATE (n:{label} {{{assigns}}})", params)

    def refresh_search(self) -> None:
        pass  # checked by the benchmark: the index follows writes

    def dump(self) -> tuple[list, list]:
        nodes = self._rows("MATCH (n) RETURN n.id, n.label, n.alt, n.status")
        edges = self._rows(
            "MATCH (a)-[r]->(b) RETURN label(r), a.id, b.id, r.evidence, r.valid_from, "
            "r.valid_to, r.status, r.role"
        )
        return nodes, edges

    def counts(self) -> tuple[int, int]:
        nodes = self._rows("MATCH (n) RETURN count(*)")[0][0]
        edges = self._rows("MATCH ()-[r]->() RETURN count(*)")[0][0]
        return nodes, edges
