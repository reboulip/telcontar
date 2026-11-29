"""Control engine: node and edge tables in the standard-library SQLite, with FTS5."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from common import (
    PATH_DEPTH,
    ROW_LIMIT,
    SEARCH_LIMIT,
    bfs_neighbourhood,
    bfs_path_length,
    chunks,
)
from projection import EDGE_COLUMNS, SEARCH_LABELS, Projection

SCHEMA = """
CREATE TABLE nodes(
  id TEXT NOT NULL UNIQUE, node_type TEXT NOT NULL,
  label TEXT, alt TEXT, kind TEXT, date TEXT, status TEXT);
CREATE TABLE edges(
  type TEXT NOT NULL, src TEXT NOT NULL, dst TEXT NOT NULL,
  source TEXT, producer TEXT, confidence REAL, evidence TEXT,
  valid_from TEXT, valid_to TEXT, status TEXT, role TEXT,
  PRIMARY KEY (src, type, dst)) WITHOUT ROWID;
"""
INDEXES = "CREATE INDEX edges_dst ON edges(dst, type, src);"
FTS = """
CREATE VIRTUAL TABLE nodes_fts USING fts5(
  label, alt, content='nodes', content_rowid='rowid',
  tokenize='unicode61 remove_diacritics 2');
"""
TRIGGERS = """
CREATE TRIGGER nodes_ai AFTER INSERT ON nodes WHEN new.node_type IN ({labels}) BEGIN
  INSERT INTO nodes_fts(rowid, label, alt) VALUES (new.rowid, new.label, new.alt);
END;
CREATE TRIGGER nodes_ad AFTER DELETE ON nodes WHEN old.node_type IN ({labels}) BEGIN
  INSERT INTO nodes_fts(nodes_fts, rowid, label, alt)
  VALUES ('delete', old.rowid, old.label, old.alt);
END;
CREATE TRIGGER nodes_au AFTER UPDATE ON nodes WHEN old.node_type IN ({labels}) BEGIN
  INSERT INTO nodes_fts(nodes_fts, rowid, label, alt)
  VALUES ('delete', old.rowid, old.label, old.alt);
  INSERT INTO nodes_fts(rowid, label, alt) VALUES (new.rowid, new.label, new.alt);
END;
""".format(labels=", ".join(f"'{label}'" for label in SEARCH_LABELS))

_FRONTIER = """
SELECT dst FROM edges WHERE src IN (SELECT value FROM json_each(?1))
UNION
SELECT src FROM edges WHERE dst IN (SELECT value FROM json_each(?1))
"""
_COLUMNS = ", ".join(EDGE_COLUMNS[2:])
_UPSERT = (
    f"INSERT INTO edges(type, src, dst, {_COLUMNS}) VALUES ({', '.join('?' * 11)}) "
    "ON CONFLICT(src, type, dst) DO UPDATE SET "
    + ", ".join(f"{c}=excluded.{c}" for c in EDGE_COLUMNS[2:])
)
_ACTIVE = "valid_to IS NULL AND status <> 'rejected'"


class SQLiteAdapter:
    name = "sqlite"

    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self.path = directory / "graph.sqlite"
        self.db: sqlite3.Connection

    # --- lifecycle ---
    def open(self, read_only: bool = False) -> None:
        uri = self.path.as_uri() + ("?mode=ro" if read_only else "?mode=rwc")
        self.db = sqlite3.connect(uri, uri=True, check_same_thread=False, isolation_level=None)
        self.db.execute("PRAGMA busy_timeout=5000")
        self.db.execute("PRAGMA cache_size=-262144")  # 256 MB
        if not read_only:
            self.db.execute("PRAGMA journal_mode=WAL")
            self.db.execute("PRAGMA synchronous=NORMAL")

    def close(self) -> None:
        self.db.close()

    def reader(self) -> SQLiteAdapter:
        other = SQLiteAdapter(self.directory)
        other.open()
        return other

    def _schema(self) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        self.open()
        self.db.executescript(SCHEMA)

    def create(self, projection: Projection, workdir: Path) -> None:
        self._schema()
        self.db.execute("BEGIN")
        for label, rows in projection.nodes.items():
            self.db.executemany(f"INSERT INTO nodes VALUES (?, '{label}', ?, ?, ?, ?, ?)", rows)
        for (rel, _, _), rows in projection.edges.items():
            self.db.executemany(
                f"INSERT INTO edges(type, src, dst, {_COLUMNS}) "
                f"VALUES ('{rel}', {', '.join('?' * 10)})",
                rows,
            )
        self.db.execute("COMMIT")
        self.db.executescript(INDEXES + FTS + TRIGGERS)
        marks = ", ".join("?" * len(SEARCH_LABELS))
        self.db.execute(
            "INSERT INTO nodes_fts(rowid, label, alt) "
            f"SELECT rowid, label, alt FROM nodes WHERE node_type IN ({marks})",
            SEARCH_LABELS,
        )
        self.db.execute("ANALYZE")
        self.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        self.close()

    def create_incremental(self, projection: Projection, batch: int) -> None:
        self._schema()
        self.db.executescript(INDEXES + FTS + TRIGGERS)
        for label, rows in projection.nodes.items():
            for part in chunks(rows, batch):
                self.db.execute("BEGIN")
                self.db.executemany(f"INSERT INTO nodes VALUES (?, '{label}', ?, ?, ?, ?, ?)", part)
                self.db.execute("COMMIT")
        for key, rows in projection.edges.items():
            for part in chunks(rows, batch):
                self.upsert(key, part)
        self.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        self.close()

    # --- queries ---
    def _neighbours(self, frontier: list[str]):
        return self.db.execute(_FRONTIER, (json.dumps(frontier),))

    def neighbourhood(self, node_id: str, depth: int) -> list[tuple[str, int]]:
        return bfs_neighbourhood(self._neighbours, node_id, depth)

    def shortest_path(self, person: str, ku: str) -> int | None:
        return bfs_path_length(self._neighbours, person, ku, PATH_DEPTH)

    def superseded_chain(self, document: str) -> list[tuple[str, int]]:
        return self.db.execute(
            """
            WITH RECURSIVE chain(id, depth) AS (
              SELECT ?, 0
              UNION
              SELECT e.dst, c.depth + 1 FROM chain c
              JOIN edges e ON e.src = c.id AND e.type = 'SUPERSEDES'
              WHERE c.depth < 10)
            SELECT id, MIN(depth) FROM chain WHERE depth > 0 GROUP BY id ORDER BY 2, 1
            """,
            (document,),
        ).fetchall()

    def search(self, text: str) -> list[str]:
        query = " OR ".join(f'"{word}"' for word in text.split())
        rows = self.db.execute(
            "SELECT n.id FROM nodes_fts JOIN nodes n ON n.rowid = nodes_fts.rowid "
            "WHERE nodes_fts MATCH ? ORDER BY bm25(nodes_fts) LIMIT ?",
            (query, SEARCH_LIMIT),
        )
        return [row[0] for row in rows]

    def current_leads(self, work_package: str) -> list[str]:
        rows = self.db.execute(
            f"SELECT src FROM edges WHERE dst = ? AND type = 'LEADS' AND {_ACTIVE} ORDER BY src",
            (work_package,),
        )
        return [row[0] for row in rows]

    def current_folder(self, folder: str) -> list[str]:
        rows = self.db.execute(
            f"SELECT src FROM edges WHERE dst = ? AND type = 'LOCATED_IN' AND {_ACTIVE} "
            "ORDER BY src LIMIT ?",
            (folder, ROW_LIMIT),
        )
        return [row[0] for row in rows]

    def doc_context(self, document: str) -> list[tuple[str, str]]:
        return self.db.execute(
            f"""
            WITH parts(id) AS (
              SELECT src FROM edges WHERE dst = ?1 AND type = 'PART_OF' AND {_ACTIVE})
            SELECT type, dst FROM edges WHERE src = ?1 AND {_ACTIVE}
            UNION SELECT type, src FROM edges WHERE dst = ?1 AND {_ACTIVE}
            UNION SELECT e.type, e.src FROM parts p JOIN edges e
              ON e.dst = p.id AND e.type IN ('MENTIONED_IN', 'EXTRACTED_FROM')
              WHERE {_ACTIVE}
            ORDER BY 1, 2 LIMIT {ROW_LIMIT}
            """,
            (document,),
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
            (concept, ROW_LIMIT),
        ).fetchall()

    def edge_list(self) -> list[tuple[str, str]]:
        return self.db.execute("SELECT src, dst FROM edges").fetchall()

    # --- writes ---
    def upsert(self, key: tuple[str, str, str], rows: list[tuple]) -> None:
        self.db.execute("BEGIN IMMEDIATE")
        self.db.executemany(_UPSERT, [(key[0], *row) for row in rows])
        self.db.execute("COMMIT")

    def add_node(self, label: str, row: tuple) -> None:
        self.db.execute(f"INSERT INTO nodes VALUES (?, '{label}', ?, ?, ?, ?, ?)", row)

    def refresh_search(self) -> None:
        pass  # triggers keep FTS5 current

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
