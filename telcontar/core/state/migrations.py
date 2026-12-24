"""The schema of ``state.db`` and the runner that brings a database up to date.

``state.db`` is local state (``<TCT_HOME>/kbs/<kb_id>/state.db``, never in the shared folder). The
version lives in ``PRAGMA user_version``. A migration is a SQL script; the runner executes each
missing script in **one** transaction, with the version bump inside it, so a crash or an error
leaves the previous version and none of the half-built tables. A database with a newer version than
this code knows is refused (``not_supported``): an older telcontar must not guess at a newer schema.

Migration 1 holds three groups of tables:

* **projection** (rebuildable from ``.tct/records/``, see ``db.py``): ``meta``, ``record_shards``,
  ``documents``, ``doc_versions``, ``contents``, ``fields``. Every row of ``documents``,
  ``contents`` and ``fields`` carries ``shard`` (the record file it came from), so a shard replay
  deletes its own rows by that column and never scans the table.
* **local-only** (lost with the file, never rebuilt, never part of ``dump_projection``): ``jobs``,
  ``scan_work``, ``fingerprints``, ``fp_untrusted``. They are created here and filled by the
  scanner; the columns of ``jobs`` follow ``telcontar.core.jobs.Job.to_record()``.
* ``search_fts`` (FTS5, created empty): the full-text index, filled by a later phase.

The projection stores the raw inputs of the file-axis state (``ignored``, ``missing_*``,
``last_change_*``), never a computed ``state`` or ``duplicate``: ``status.py`` derives them.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator

from telcontar.core.errors import ErrorCode, TctError

MIGRATION_1 = """
CREATE TABLE meta(
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE record_shards(
    rel TEXT PRIMARY KEY,
    size INTEGER NOT NULL,
    mtime_ns INTEGER NOT NULL
);
CREATE TABLE documents(
    doc_id TEXT PRIMARY KEY,
    shard TEXT NOT NULL,
    path TEXT NOT NULL,
    content_id TEXT NOT NULL,
    missing_since TEXT,
    missing_scan TEXT,
    first_seen_at TEXT,
    first_seen_scan TEXT,
    last_change_kind TEXT NOT NULL,
    last_change_at TEXT,
    last_change_scan TEXT,
    last_change_from TEXT,
    ignored INTEGER NOT NULL DEFAULT 0,
    excluded INTEGER NOT NULL DEFAULT 0,
    quarantined INTEGER NOT NULL DEFAULT 0,
    prequal_producer TEXT,
    prequal_at TEXT
);
CREATE INDEX documents_shard ON documents(shard);
CREATE INDEX documents_path ON documents(path);
CREATE INDEX documents_content ON documents(content_id);
CREATE TABLE doc_versions(
    doc_id TEXT NOT NULL REFERENCES documents(doc_id) ON DELETE CASCADE,
    seq INTEGER NOT NULL,
    content_id TEXT NOT NULL,
    until TEXT,
    scan TEXT,
    PRIMARY KEY(doc_id, seq)
);
CREATE TABLE contents(
    content_id TEXT PRIMARY KEY,
    shard TEXT NOT NULL,
    size INTEGER NOT NULL,
    failed_reason TEXT,
    failed_at TEXT,
    embedded_json TEXT,
    prequal_producer TEXT,
    prequal_at TEXT
);
CREATE INDEX contents_shard ON contents(shard);
CREATE TABLE fields(
    owner_kind TEXT NOT NULL CHECK(owner_kind IN ('doc', 'content')),
    owner_id TEXT NOT NULL,
    name TEXT NOT NULL,
    shard TEXT NOT NULL,
    value_json TEXT NOT NULL,
    source TEXT NOT NULL,
    confidence REAL NOT NULL,
    producer TEXT NOT NULL,
    at TEXT NOT NULL,
    basis_content_id TEXT NOT NULL,
    basis_json TEXT NOT NULL,
    PRIMARY KEY(owner_kind, owner_id, name)
);
CREATE INDEX fields_shard ON fields(shard);
CREATE TABLE jobs(
    job_id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    kb TEXT,
    state TEXT NOT NULL,
    done INTEGER NOT NULL DEFAULT 0,
    total INTEGER,
    params_json TEXT,
    checkpoint_json TEXT,
    result_json TEXT,
    error_json TEXT,
    created_at TEXT NOT NULL,
    started_at TEXT,
    ended_at TEXT
);
CREATE INDEX jobs_state ON jobs(state);
CREATE TABLE scan_work(
    scan_id TEXT NOT NULL,
    phase TEXT NOT NULL,
    path TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    PRIMARY KEY(scan_id, phase, path)
);
CREATE TABLE fingerprints(
    path TEXT PRIMARY KEY,
    size INTEGER NOT NULL,
    mtime_ns INTEGER NOT NULL,
    content_id TEXT,
    hashed_scan TEXT
);
CREATE TABLE fp_untrusted(
    path TEXT PRIMARY KEY
);
CREATE VIRTUAL TABLE search_fts USING fts5(
    text,
    kind UNINDEXED,
    ref UNINDEXED,
    locator UNINDEXED,
    tokenize='unicode61 remove_diacritics 2'
);
"""

MIGRATION_2 = """
-- local-only: what the core handed to a facade that sends text out of the machine (DEP-03)
CREATE TABLE egress(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at TEXT NOT NULL,
    actor TEXT NOT NULL,
    destination TEXT NOT NULL,
    doc_id TEXT NOT NULL,
    content_id TEXT NOT NULL,
    chars INTEGER NOT NULL,
    decision TEXT NOT NULL
);
"""

MIGRATION_3 = """
-- projection: a document whose file a plan moved to the trash (marker ``trashed``)
ALTER TABLE documents ADD COLUMN trashed INTEGER NOT NULL DEFAULT 0;
"""

MIGRATION_4 = """
-- projection: the fragments of a content (AH1), replayed from the ``fragment`` records
CREATE TABLE fragments(
    fragment_id TEXT PRIMARY KEY,
    content_id TEXT NOT NULL,
    shard TEXT NOT NULL,
    seq INTEGER NOT NULL,
    locator TEXT NOT NULL,
    text_hash TEXT NOT NULL,
    chars INTEGER NOT NULL,
    tokens INTEGER NOT NULL
);
CREATE INDEX fragments_shard ON fragments(shard);
CREATE INDEX fragments_content ON fragments(content_id, seq);
CREATE INDEX fragments_hash ON fragments(text_hash);
"""

MIGRATION_5 = """
-- local: the egress log gains the fragment served and the reason of a block or a mask (AH2)
ALTER TABLE egress ADD COLUMN fragment_id TEXT;
ALTER TABLE egress ADD COLUMN reason TEXT;
"""

MIGRATION_6 = """
-- local: what each analysis operation cost, for reporting only (AH3); a cap never reads it
CREATE TABLE ledger(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at TEXT NOT NULL,
    operation TEXT NOT NULL,
    doc_id TEXT,
    content_id TEXT,
    producer TEXT NOT NULL,
    model TEXT,
    tokens INTEGER NOT NULL,
    price_usd REAL
);
"""

MIGRATION_7 = """
-- local: the worklists ``analyze`` prepares, and what was offered to a runtime already (AH5)
CREATE TABLE worklist(
    worklist_id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    depth TEXT NOT NULL,
    batch_tokens INTEGER NOT NULL,
    model TEXT,
    selection_json TEXT NOT NULL,
    estimate_json TEXT NOT NULL,
    counts_json TEXT NOT NULL
);
CREATE TABLE worklist_item(
    worklist_id TEXT NOT NULL,
    seq INTEGER NOT NULL,
    doc_id TEXT NOT NULL,
    content_id TEXT NOT NULL,
    fragments_json TEXT NOT NULL,
    tokens INTEGER NOT NULL,
    fields_json TEXT NOT NULL,
    offers INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'pending',
    PRIMARY KEY (worklist_id, seq)
);
CREATE TABLE offer(
    doc_id TEXT NOT NULL,
    depth TEXT NOT NULL,
    text_hash TEXT NOT NULL,
    count INTEGER NOT NULL,
    at TEXT NOT NULL,
    PRIMARY KEY (doc_id, depth, text_hash)
);
"""

MIGRATION_8 = """
-- local: the runs of the placement engine and what each said about each document (AJ3)
CREATE TABLE placement_run(
    run_id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    taxonomy_version INTEGER NOT NULL,
    selection_json TEXT NOT NULL,
    counts_json TEXT NOT NULL
);
CREATE TABLE placement_item(
    run_id TEXT NOT NULL,
    doc_id TEXT NOT NULL,
    category TEXT,
    confidence REAL NOT NULL,
    stage TEXT,
    decided INTEGER NOT NULL,
    producer TEXT NOT NULL,
    candidates_json TEXT NOT NULL,
    tokens INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (run_id, doc_id)
);
"""

MIGRATION_9 = """
-- the row numbers of the content and fragment rows of search_fts, to delete them without a scan
CREATE TABLE search_row(
    row INTEGER PRIMARY KEY,
    kind TEXT NOT NULL,
    ref TEXT NOT NULL
);
CREATE INDEX search_row_ref ON search_row(kind, ref);
INSERT INTO search_row(row, kind, ref)
    SELECT rowid, kind, ref FROM search_fts WHERE kind IN ('content', 'fragment');
"""

MIGRATION_10 = """
-- local: an offer counts once a runtime read the text (``doc.text``), no more when it is only served
CREATE INDEX worklist_item_doc ON worklist_item(doc_id);
-- what was served and never read is offered again
DELETE FROM offer WHERE doc_id NOT IN (SELECT doc_id FROM egress WHERE decision <> 'blocked');
"""

MIGRATION_11 = """
-- the note rows too: looking for a changed note reads them, not the whole index
INSERT INTO search_row(row, kind, ref)
    SELECT rowid, kind, ref FROM search_fts WHERE kind = 'note';
"""

# One script per version, oldest first. A later phase appends a script and never edits an old one.
MIGRATIONS: tuple[str, ...] = (
    MIGRATION_1,
    MIGRATION_2,
    MIGRATION_3,
    MIGRATION_4,
    MIGRATION_5,
    MIGRATION_6,
    MIGRATION_7,
    MIGRATION_8,
    MIGRATION_9,
    MIGRATION_10,
    MIGRATION_11,
)
SCHEMA_VERSION = len(MIGRATIONS)

PROJECTION_TABLES = ("documents", "doc_versions", "contents", "fields", "fragments")
LOCAL_TABLES = (
    "jobs",
    "scan_work",
    "fingerprints",
    "fp_untrusted",
    "egress",
    "ledger",
    "worklist",
    "worklist_item",
    "offer",
    "placement_run",
    "placement_item",
)


def current_version(conn: sqlite3.Connection) -> int:
    """The schema version stored in the database (0 for a new file)."""
    return int(conn.execute("PRAGMA user_version").fetchone()[0])


def statements(script: str) -> Iterator[str]:
    """Split a script into complete SQL statements (``executescript`` would commit first)."""
    buffer = ""
    for line in script.splitlines(keepends=True):
        buffer += line
        if sqlite3.complete_statement(buffer):
            yield buffer.strip()
            buffer = ""
    if buffer.strip():
        raise ValueError(f"incomplete SQL statement: {buffer.strip()[:60]!r}")


def migrate(conn: sqlite3.Connection) -> int:
    """Bring ``conn`` (autocommit mode, ``isolation_level=None``) to the newest schema.

    Return the version reached. Raise ``TctError(not_supported)`` if the database is newer than
    this code. Any other failure is the raw ``sqlite3`` error, after a rollback.
    """
    wanted = len(MIGRATIONS)
    version = current_version(conn)
    if version > wanted:
        raise TctError(
            ErrorCode.not_supported,
            f"the index of this base (state.db) has schema {version}; this telcontar knows {wanted}",
            "Update telcontar, or move state.db aside: it is rebuilt from .tct/ at the next open.",
            {"schema": version, "supported": wanted},
        )
    for number in range(version + 1, wanted + 1):
        conn.execute("BEGIN IMMEDIATE")
        try:
            if current_version(conn) >= number:  # another process migrated while we waited
                conn.execute("ROLLBACK")
                continue
            for statement in statements(MIGRATIONS[number - 1]):
                conn.execute(statement)
            conn.execute(f"PRAGMA user_version = {number}")
            conn.execute("COMMIT")
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
    return wanted
