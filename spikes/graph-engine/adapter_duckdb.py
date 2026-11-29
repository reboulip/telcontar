"""Plan B engine: DuckDB node and edge tables, queried with DuckPGQ where it can express them.

Two variants share one database:

- ``duckpgq``: neighbourhood and shortest path use SQL/PGQ ``ANY SHORTEST``.
- ``duckdb_sql``: the same two queries as an application-side BFS over plain SQL.

The other journey queries are plain SQL in both: DuckPGQ cannot filter edges inside a quantified
path pattern, so type or validity filtered walks stay in SQL.
"""

from __future__ import annotations

import threading
from pathlib import Path

import duckdb
from common import (
    PATH_DEPTH,
    ROW_LIMIT,
    SEARCH_LIMIT,
    bfs_neighbourhood,
    bfs_path_length,
    chunks,
    write_csv,
)
from fetch_extensions import path_of
from projection import EDGE_COLUMNS, SEARCH_LABELS, Projection

SCHEMA = """
CREATE TABLE nodes(
  id VARCHAR PRIMARY KEY, node_type VARCHAR NOT NULL,
  label VARCHAR, alt VARCHAR, kind VARCHAR, date VARCHAR, status VARCHAR);
CREATE TABLE edges(
  type VARCHAR NOT NULL, src VARCHAR NOT NULL, dst VARCHAR NOT NULL,
  source VARCHAR, producer VARCHAR, confidence DOUBLE, evidence VARCHAR,
  valid_from VARCHAR, valid_to VARCHAR, status VARCHAR, role VARCHAR,
  PRIMARY KEY (src, type, dst));
"""
PROPERTY_GRAPH = """
CREATE PROPERTY GRAPH g
  VERTEX TABLES (nodes)
  EDGE TABLES (edges
    SOURCE KEY (src) REFERENCES nodes (id)
    DESTINATION KEY (dst) REFERENCES nodes (id)
    LABEL edges)
"""
# DuckDB's full-text index is a snapshot: it does not follow later writes.
FTS_INDEX = (
    "PRAGMA create_fts_index('search_nodes', 'id', 'label', 'alt', "
    "stemmer='french', stopwords='none', strip_accents=1, lower=1, overwrite=1)"
)
_FRONTIER = """
WITH f(id) AS (SELECT unnest($frontier))
SELECT dst FROM edges SEMI JOIN f ON edges.src = f.id
UNION
SELECT src FROM edges SEMI JOIN f ON edges.dst = f.id
"""
_ACTIVE = "valid_to IS NULL AND status <> 'rejected'"
_EDGE_NAMES = ("type", "src", "dst", *EDGE_COLUMNS[2:])
_NODE_NAMES = ("id", "node_type", "label", "alt", "kind", "date", "status")


def _unnest(table: str, names: tuple[str, ...]) -> str:
    """One set-based insert from a list per column (``executemany`` goes row by row)."""
    types = {"confidence": "DOUBLE[]"}
    values = ", ".join(f"unnest(CAST(${n} AS {types.get(n, 'VARCHAR[]')}))" for n in names)
    return f"INSERT INTO {table}({', '.join(names)}) SELECT {values}"


_UPSERT = (
    _unnest("edges", _EDGE_NAMES)
    + " ON CONFLICT (src, type, dst) DO UPDATE SET "
    + ", ".join(f"{c}=excluded.{c}" for c in EDGE_COLUMNS[2:])
)


class DuckDBAdapter:
    def __init__(self, directory: Path, pgq: bool = True) -> None:
        self.directory = directory
        self.path = directory / "graph.duckdb"
        self.pgq = pgq
        self.name = "duckpgq" if pgq else "duckdb_sql"
        self.db: duckdb.DuckDBPyConnection
        self._search_lock = threading.Lock()

    # --- lifecycle ---
    def _prepare_session(self) -> None:
        # Per cursor: DuckDB 2.0 enables an extension grammar per connection.
        self.db.execute("SET active_grammar_extensions = ['duckpgq']")

    def open(self, read_only: bool = False) -> None:
        self.db = duckdb.connect(
            str(self.path),
            read_only=read_only,
            config={
                "threads": 2,
                "memory_limit": "512MB",
                "autoinstall_known_extensions": False,
                "autoload_known_extensions": False,
                "extension_directory": str(path_of("duckdb")),
            },
        )
        for name in ("duckpgq", "fts"):
            self.db.execute(f"LOAD {name}")
        self._prepare_session()

    def close(self) -> None:
        self.db.close()

    def reader(self) -> DuckDBAdapter:
        other = DuckDBAdapter(self.directory, self.pgq)
        other.db = self.db.cursor()
        other._prepare_session()
        return other

    def _schema(self) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        self.open()
        self.db.execute(SCHEMA)

    def _search_index(self) -> None:
        labels = ", ".join(f"'{label}'" for label in SEARCH_LABELS)
        self.db.execute(
            "CREATE OR REPLACE TABLE search_nodes AS "
            f"SELECT id, label, alt FROM nodes WHERE node_type IN ({labels})"
        )
        self.db.execute(FTS_INDEX)

    def create(self, projection: Projection, workdir: Path) -> None:
        self._schema()
        nodes_csv, edges_csv = workdir / "nodes.csv", workdir / "edges.csv"
        write_csv(
            nodes_csv,
            ((row[0], label, *row[1:]) for label, rows in projection.nodes.items() for row in rows),
        )
        write_csv(
            edges_csv,
            ((rel, *row) for (rel, _, _), rows in projection.edges.items() for row in rows),
        )
        options = "(HEADER false, QUOTE '\"', ESCAPE '\"', NULLSTR '')"
        self.db.execute(f"COPY nodes FROM '{nodes_csv.as_posix()}' {options}")
        self.db.execute(f"COPY edges FROM '{edges_csv.as_posix()}' {options}")
        self.db.execute(PROPERTY_GRAPH)
        self._search_index()
        self.db.execute("CHECKPOINT")
        self.close()

    def create_incremental(self, projection: Projection, batch: int) -> None:
        self._schema()
        self.db.execute(PROPERTY_GRAPH)
        for label, rows in projection.nodes.items():
            for part in chunks(rows, batch):
                self.db.execute("BEGIN")
                full = [(row[0], label, *row[1:]) for row in part]
                self.db.execute(_unnest("nodes", _NODE_NAMES), _columns(_NODE_NAMES, full))
                self.db.execute("COMMIT")
        for key, rows in projection.edges.items():
            for part in chunks(rows, batch):
                self.upsert(key, part)
        self._search_index()
        self.db.execute("CHECKPOINT")
        self.close()

    # --- queries ---
    def _neighbours(self, frontier: list[str]):
        return self.db.execute(_FRONTIER, {"frontier": frontier}).fetchall()

    def neighbourhood(self, node_id: str, depth: int) -> list[tuple[str, int]]:
        if not self.pgq:
            return bfs_neighbourhood(self._neighbours, node_id, depth)
        return self.db.execute(
            f"""
            SELECT id, depth FROM graph_table(g
              MATCH p = ANY SHORTEST (a:nodes WHERE a.id = {_quote(node_id)})
                -[e:edges]-{{1,{int(depth)}}}(b:nodes)
              COLUMNS (b.id AS id, path_length(p) AS depth))
            WHERE id <> {_quote(node_id)}
            ORDER BY depth, id LIMIT {ROW_LIMIT}
            """
        ).fetchall()

    def shortest_path(self, person: str, ku: str) -> int | None:
        if not self.pgq:
            return bfs_path_length(self._neighbours, person, ku, PATH_DEPTH)
        row = self.db.execute(
            f"""
            FROM graph_table(g
              MATCH p = ANY SHORTEST (a:nodes WHERE a.id = {_quote(person)})
                -[e:edges]-{{1,{PATH_DEPTH}}}(b:nodes WHERE b.id = {_quote(ku)})
              COLUMNS (path_length(p) AS depth))
            """
        ).fetchone()
        return None if row is None else row[0]

    def superseded_chain(self, document: str) -> list[tuple[str, int]]:
        return self.db.execute(
            """
            WITH RECURSIVE chain(id, depth) AS (
              SELECT CAST(? AS VARCHAR), 0
              UNION
              SELECT e.dst, c.depth + 1 FROM chain c
              JOIN edges e ON e.src = c.id AND e.type = 'SUPERSEDES'
              WHERE c.depth < 10)
            SELECT id, MIN(depth) FROM chain WHERE depth > 0 GROUP BY id ORDER BY 2, 1
            """,
            [document],
        ).fetchall()

    def search(self, text: str) -> list[str]:
        rows = self.db.execute(
            "SELECT id FROM (SELECT id, fts_main_search_nodes.match_bm25(id, ?) AS score "
            "FROM search_nodes) WHERE score IS NOT NULL ORDER BY score DESC LIMIT ?",
            [text, SEARCH_LIMIT],
        ).fetchall()
        return [row[0] for row in rows]

    def current_leads(self, work_package: str) -> list[str]:
        rows = self.db.execute(
            f"SELECT src FROM edges WHERE dst = ? AND type = 'LEADS' AND {_ACTIVE} ORDER BY src",
            [work_package],
        ).fetchall()
        return [row[0] for row in rows]

    def current_folder(self, folder: str) -> list[str]:
        rows = self.db.execute(
            f"SELECT src FROM edges WHERE dst = ? AND type = 'LOCATED_IN' AND {_ACTIVE} "
            "ORDER BY src LIMIT ?",
            [folder, ROW_LIMIT],
        ).fetchall()
        return [row[0] for row in rows]

    def doc_context(self, document: str) -> list[tuple[str, str]]:
        return self.db.execute(
            f"""
            WITH parts AS (
              SELECT src AS id FROM edges WHERE dst = $d AND type = 'PART_OF' AND {_ACTIVE})
            SELECT type, dst FROM edges WHERE src = $d AND {_ACTIVE}
            UNION SELECT type, src FROM edges WHERE dst = $d AND {_ACTIVE}
            UNION SELECT e.type, e.src FROM parts p JOIN edges e ON e.dst = p.id
              WHERE e.type IN ('MENTIONED_IN', 'EXTRACTED_FROM') AND {_ACTIVE}
            ORDER BY 1, 2 LIMIT {ROW_LIMIT}
            """,
            {"d": document},
        ).fetchall()

    def who_decided(self, concept: str) -> list[tuple]:
        return self.db.execute(
            """
            SELECT d.dst, k.id, k.date, x.dst, po.dst
            FROM edges a
            JOIN nodes k ON k.id = a.src AND k.node_type = 'KnowledgeUnit'
            JOIN edges d ON d.src = k.id AND d.type = 'DECIDED_BY'
            JOIN edges x ON x.src = k.id AND x.type = 'EXTRACTED_FROM'
            JOIN edges po ON po.src = x.dst AND po.type = 'PART_OF'
            WHERE a.dst = ? AND a.type = 'ABOUT'
              AND k.kind = 'decision' AND k.status = 'in_force'
            ORDER BY k.date DESC, k.id LIMIT ?
            """,
            [concept, ROW_LIMIT],
        ).fetchall()

    def edge_list(self) -> list[tuple[str, str]]:
        return self.db.execute("SELECT src, dst FROM edges").fetchall()

    def native_pagerank(self) -> list[tuple]:
        return self.db.execute("SELECT * FROM pagerank(g, nodes, edges)").fetchall()

    # --- writes ---
    def upsert(self, key: tuple[str, str, str], rows: list[tuple]) -> None:
        self.db.execute("BEGIN")
        full = [(key[0], *row) for row in rows]
        self.db.execute(_UPSERT, _columns(_EDGE_NAMES, full))
        self.db.execute("COMMIT")

    def add_node(self, label: str, row: tuple) -> None:
        self.db.execute(f"INSERT INTO nodes VALUES (?, '{label}', ?, ?, ?, ?, ?)", list(row))

    def refresh_search(self) -> None:
        self._search_index()

    def dump(self) -> tuple[list, list]:
        nodes = self.db.execute("SELECT id, label, alt, status FROM nodes").fetchall()
        edges = self.db.execute(
            "SELECT type, src, dst, evidence, valid_from, valid_to, status, role FROM edges"
        ).fetchall()
        return nodes, edges

    def counts(self) -> tuple[int, int]:
        nodes = self.db.execute("SELECT count(*) FROM nodes").fetchone()[0]
        edges = self.db.execute("SELECT count(*) FROM edges").fetchone()[0]
        return nodes, edges


def _columns(names: tuple[str, ...], rows: list[tuple]) -> dict[str, list]:
    return {name: [row[i] for row in rows] for i, name in enumerate(names)}


def _quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"
