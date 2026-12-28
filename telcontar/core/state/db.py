"""``StateDB``: the SQLite operational state of one base (ADR-07), rebuildable from ``.tct/records/``.

The file ``state.db`` sits in the local state directory of the base, never in the shared folder.
It holds a **projection** of the document and content records (what a query needs, without reading
the JSONL files), the local-only tables of the scanner (jobs, fingerprints, scan work) and an empty
FTS5 table. ``migrations.py`` owns the schema.

Keeping the projection in step with the records, one code path for everything:

* ``record_shards`` is the watermark: for each record file, the ``(size, mtime_ns)`` it had when
  it was last replayed. At every open (and whenever the scanner calls ``catch_up``) each file whose
  stamp differs is **replayed in full**: the rows that came from that file are deleted (by the
  ``shard`` column, never by a table scan) and the live records of the file are inserted again.
  Last write wins inside a file; a tombstone removes the rows of its id; a file that vanished loses
  its rows. The whole catch-up is one transaction, so a crash leaves the previous consistent state.
* A missing ``state.db`` means every file changed: opening it is a rebuild. ``rebuild()`` does the
  same on demand, clearing the projection first, in place, in one transaction (the file is never
  replaced or deleted).
* ``ignored`` depends on ``.tctignore``, which can change without any record write: it is
  recomputed for every document at every catch-up.
* A ``state.db`` that SQLite cannot read is renamed to ``state.db.corrupt-<stamp>`` (with its
  ``-wal`` and ``-shm`` when SQLite left them: closing the failed connection may already have
  removed them) and a fresh one is built. Nothing is lost that ``.tct/`` cannot give back, except
  the local-only tables (jobs, fingerprints, scan work). One with a newer schema, or a Python
  without FTS5, is refused with ``not_supported``.

The projection stores the raw file-axis inputs only; ``status.py`` derives ``state`` and
``duplicate``. ``dump_projection()`` returns the projection tables (not ``meta``, not
``record_shards``, not the local-only tables): deleting ``state.db`` and reopening, or calling
``rebuild()``, gives an identical dump.

Threading: one connection (``check_same_thread=False``) behind one ``RLock``. Command handlers and
job threads share it; a long rebuild blocks the others. ``transaction()`` and ``query()`` are the
public way in for the scanner and other state modules. A busy database (another process) becomes
``TctError(job_running)``, never a raw ``sqlite3`` error. The module never deletes a file.
"""

from __future__ import annotations

import json
import logging
import math
import os
import sqlite3
import threading
from collections.abc import Callable, Generator, Iterable, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC
from pathlib import Path
from typing import Any

from telcontar.core.clock import Clock, now_iso
from telcontar.core.errors import INTERNAL_HINT, ErrorCode, TctError
from telcontar.core.repository.ignore import IgnoreMatcher
from telcontar.core.repository.layout import SHARDED_DIRS, Layout
from telcontar.core.repository.store import RecordStore
from telcontar.core.state import search
from telcontar.core.state.migrations import PROJECTION_TABLES, migrate
from telcontar.core.state.status import annotate_states

logger = logging.getLogger(__name__)

BUSY_TIMEOUT_MS = 5000
FTS5_PROBE = "CREATE VIRTUAL TABLE temp.tct_fts5_probe USING fts5(x)"

_DOC_DIR = SHARDED_DIRS["doc"] + "/"
_CONTENT_DIR = SHARDED_DIRS["content"] + "/"
_FRAGMENT_DIR = SHARDED_DIRS["fragment"] + "/"
_PRIMARY_KEYS = {
    "documents": "doc_id",
    "doc_versions": "doc_id, seq",
    "contents": "content_id",
    "fields": "owner_kind, owner_id, name",
    "fragments": "fragment_id",
}
_CLEARED_BY_REBUILD = (
    "search_fts",
    "search_row",
    "fragments",
    "doc_versions",
    "fields",
    "documents",
    "contents",
    "record_shards",
)
_SQLITE_BUSY, _SQLITE_LOCKED, _SQLITE_CORRUPT, _SQLITE_NOTADB = 5, 6, 11, 26
_INT_LIMIT = 2**63


@dataclass(frozen=True)
class CatchUpReport:
    """What a catch-up or a rebuild did. ``documents`` and ``contents`` are the totals after it."""

    shards_replayed: int
    shards_removed: int
    ignored_changed: int
    documents: int
    contents: int


# -- errors ---------------------------------------------------------------------------------------


def _code(exc: sqlite3.Error) -> int | None:
    code = getattr(exc, "sqlite_errorcode", None)
    return code & 0xFF if isinstance(code, int) else None


def _is_corrupt(exc: sqlite3.Error) -> bool:
    if _code(exc) in (_SQLITE_CORRUPT, _SQLITE_NOTADB):
        return True
    text = str(exc).lower()
    return "not a database" in text or "malformed" in text


def _is_busy(exc: sqlite3.Error) -> bool:
    if _code(exc) in (_SQLITE_BUSY, _SQLITE_LOCKED):
        return True
    return "is locked" in str(exc).lower()


def _to_tct(exc: sqlite3.Error) -> TctError:
    if _is_busy(exc):
        return TctError(
            ErrorCode.job_running,
            "the index of this base (state.db) is busy",
            "another telcontar process is using this base's index",
        )
    if _is_corrupt(exc):
        return TctError(
            ErrorCode.internal,
            "the index of this base (state.db) is damaged",
            "Open the base again: a damaged index is set aside and rebuilt from .tct/.",
        )
    return TctError(
        ErrorCode.internal,
        f"the index of this base (state.db) failed: {exc}",
        f"{INTERNAL_HINT} kb.rebuild recreates the index from .tct/.",
    )


@contextmanager
def _mapped() -> Generator[None]:
    """Turn a raw ``sqlite3`` error into a ``TctError``."""
    try:
        yield
    except sqlite3.Error as exc:
        raise _to_tct(exc) from exc


# -- small helpers for reading stored records defensively -----------------------------------------


def _obj(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _text(value: Any) -> str | None:
    """A string SQLite can store (a lone surrogate from a hand-edited record cannot be bound)."""
    if not isinstance(value, str):
        return None
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return None
    return value


def _int(value: Any, default: int = 0) -> int:
    ok = (
        isinstance(value, int) and not isinstance(value, bool) and -_INT_LIMIT <= value < _INT_LIMIT
    )
    return value if ok else default


def _real(value: Any) -> float:
    ok = isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)
    return float(value) if ok else 0.0


def _flag(value: Any) -> int:
    return 1 if value is True else 0


def _json(value: Any) -> str:
    """Canonical JSON text of a stored value (ASCII only, keys sorted: same text on every run)."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def _is_projected(rel: str) -> bool:
    return rel.startswith((_DOC_DIR, _CONTENT_DIR, _FRAGMENT_DIR))


# -- the database ---------------------------------------------------------------------------------


class StateDB:
    """The state database of one open base. Build it with ``StateDB.open``."""

    def __init__(
        self,
        path: Path,
        *,
        layout: Layout,
        records: RecordStore,
        clock: Clock,
        ignore: Callable[[], IgnoreMatcher],
    ) -> None:
        self._path = path
        self._layout = layout
        self._records = records
        self._clock = clock
        self._ignore = ignore
        self._lock = threading.RLock()
        self._conn: sqlite3.Connection | None = None
        self._depth = 0

    @classmethod
    def open(
        cls,
        path: Path,
        *,
        layout: Layout,
        records: RecordStore,
        clock: Clock,
        ignore: Callable[[], IgnoreMatcher],
    ) -> StateDB:
        """Open (or create) ``path``, migrate it and catch the projection up with the records.

        A damaged file is set aside and replaced by a rebuilt one. A newer schema or a missing
        FTS5 raises ``not_supported``; a busy file raises ``job_running``.
        """
        path.parent.mkdir(parents=True, exist_ok=True)
        for attempt in (1, 2):
            db = cls(path, layout=layout, records=records, clock=clock, ignore=ignore)
            try:
                db._start()
                return db
            except sqlite3.Error as exc:
                if attempt == 1 and _is_corrupt(exc) and not _is_busy(exc):
                    _set_aside(path, clock)
                    continue
                raise _to_tct(exc) from exc
        raise TctError(ErrorCode.internal, "the index of this base could not be opened")

    @property
    def path(self) -> Path:
        return self._path

    # -- connection -----------------------------------------------------------------------------

    def _start(self) -> None:
        conn = sqlite3.connect(
            os.fspath(self._path),
            timeout=BUSY_TIMEOUT_MS / 1000,
            isolation_level=None,
            check_same_thread=False,
        )
        self._conn = conn
        try:
            conn.row_factory = sqlite3.Row
            conn.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
            conn.execute("PRAGMA journal_mode = WAL")
            conn.execute("PRAGMA synchronous = NORMAL")
            conn.execute("PRAGMA foreign_keys = ON")
            _require_fts5(conn)
            migrate(conn)
            self._sync(full=False)
        except BaseException:
            self.close()
            raise

    def close(self) -> None:
        """Close the connection. Safe to call twice; later use raises ``internal``."""
        with self._lock:
            conn, self._conn = self._conn, None
            self._depth = 0
            if conn is not None:
                try:
                    conn.close()
                except sqlite3.Error:
                    logger.warning("closing %s failed", self._path.parent.name, exc_info=True)

    def _connection(self) -> sqlite3.Connection:
        if self._conn is None:
            raise TctError(ErrorCode.internal, "the index of this base (state.db) is closed")
        return self._conn

    @contextmanager
    def _txn(self) -> Generator[sqlite3.Connection]:
        """``BEGIN IMMEDIATE`` ... ``COMMIT``; a nested use on the same thread joins the outer one.
        Raw ``sqlite3`` errors; the public wrappers map them."""
        with self._lock:
            conn = self._connection()
            if self._depth:
                self._depth += 1
                try:
                    yield conn
                finally:
                    self._depth -= 1
                return
            conn.execute("BEGIN IMMEDIATE")
            self._depth = 1
            try:
                yield conn
                conn.execute("COMMIT")
            except BaseException:
                if conn.in_transaction:
                    try:
                        conn.execute("ROLLBACK")
                    except sqlite3.Error:
                        logger.warning(
                            "rollback failed on %s", self._path.parent.name, exc_info=True
                        )
                raise
            finally:
                self._depth = 0

    @contextmanager
    def _snapshot(self) -> Generator[sqlite3.Connection]:
        """A read transaction: several queries that see one consistent state."""
        with self._lock:
            conn = self._connection()
            if conn.in_transaction:
                yield conn
                return
            conn.execute("BEGIN")
            try:
                yield conn
            finally:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")

    # -- public access for the scanner and other state modules ---------------------------------

    @contextmanager
    def transaction(self) -> Generator[sqlite3.Connection]:
        """Hold the lock and run a write transaction; commit on exit, roll back on an error.

        Yields the shared connection (rows are ``sqlite3.Row``). A transaction opened inside
        another one on the same thread joins it. Do not keep the connection after the block.
        """
        with _mapped(), self._txn() as conn:
            yield conn

    def query(self, sql: str, params: Sequence[Any] | Mapping[str, Any] = ()) -> list[sqlite3.Row]:
        """Run one statement and return all its rows. Inside ``transaction()`` it sees the
        uncommitted writes of that transaction."""
        with self._lock, _mapped():
            return self._connection().execute(sql, params).fetchall()

    # -- catch-up and rebuild -------------------------------------------------------------------

    def catch_up(self) -> CatchUpReport:
        """Replay the record files that changed since they were last replayed (one transaction)."""
        with self._lock, _mapped():
            return self._sync(full=False)

    def catch_up_file(self, rel: str) -> None:
        """Replay one record file, the one the caller has just written. The other files, and
        ``ignored``, wait for the next ``catch_up``: the cost follows the change, not the base."""
        with self._lock, _mapped():
            stamp = self._records.shard_stamp(rel)
            with self._txn() as conn:
                self._replay(conn, rel, stamp)

    def rebuild(self) -> CatchUpReport:
        """Clear the projection and replay every record file, in place, in one transaction.

        The local-only tables (jobs, fingerprints, scan work) are kept.
        """
        with self._lock, _mapped():
            return self._sync(full=True)

    def _sync(self, *, full: bool) -> CatchUpReport:
        # Stamps first, then the files: a write between the two makes the stored stamp older than
        # the data we read, so the next catch-up replays that file once more (harmless). Every write
        # grows a file (append) or replaces it (new mtime), so a stamp always moves on a write.
        stamps = {
            rel: stamp for rel, stamp in self._records.shard_stamps().items() if _is_projected(rel)
        }
        with self._txn() as conn:
            if full:
                for table in _CLEARED_BY_REBUILD:
                    conn.execute(f"DELETE FROM {table}")
            known = {
                row["rel"]: (row["size"], row["mtime_ns"])
                for row in conn.execute("SELECT rel, size, mtime_ns FROM record_shards")
            }
            gone = sorted(set(known) - set(stamps))
            changed = sorted(rel for rel, stamp in stamps.items() if known.get(rel) != stamp)
            for rel in gone:
                self._delete_shard_rows(conn, rel)
                conn.execute("DELETE FROM record_shards WHERE rel = ?", (rel,))
            for rel in changed:
                self._replay(conn, rel, stamps[rel])
            flipped = self._refresh_ignored(conn)
            if full or changed or gone:
                key = "last_rebuild_at" if full else "last_catch_up_at"
                conn.execute(
                    "INSERT INTO meta(key, value) VALUES(?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                    (key, now_iso(self._clock)),
                )
            documents = conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
            contents = conn.execute("SELECT COUNT(*) FROM contents").fetchone()[0]
        return CatchUpReport(len(changed), len(gone), flipped, documents, contents)

    def _replay(self, conn: sqlite3.Connection, rel: str, stamp: tuple[int, int]) -> None:
        """Replay ``rel`` in full and remember the ``stamp`` it had before it was read."""
        self._replay_shard(conn, rel)
        conn.execute(
            "INSERT INTO record_shards(rel, size, mtime_ns) VALUES(?, ?, ?) ON CONFLICT(rel) "
            "DO UPDATE SET size = excluded.size, mtime_ns = excluded.mtime_ns",
            (rel, *stamp),
        )

    @staticmethod
    def _delete_shard_rows(conn: sqlite3.Connection, rel: str) -> None:
        conn.execute("DELETE FROM documents WHERE shard = ?", (rel,))  # doc_versions cascade
        conn.execute("DELETE FROM contents WHERE shard = ?", (rel,))
        conn.execute("DELETE FROM fields WHERE shard = ?", (rel,))
        conn.execute("DELETE FROM fragments WHERE shard = ?", (rel,))

    def _replay_fragments(self, conn: sqlite3.Connection, rel: str) -> None:
        live: dict[str, dict[str, Any]] = {}
        for record in self._records.read_records(rel):
            if record.kind != "fragment" or _text(record.id) is None:
                continue
            if record.op == "upsert" and record.data is not None:
                live[record.id] = record.data
            else:
                live.pop(record.id, None)
        self._delete_shard_rows(conn, rel)
        ids = sorted(live)
        conn.executemany("DELETE FROM fragments WHERE fragment_id = ?", [(i,) for i in ids])
        conn.executemany(
            "INSERT INTO fragments(fragment_id, content_id, shard, seq, locator, text_hash, chars, "
            "tokens) VALUES(?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    i,
                    i.split("#", 1)[0],
                    rel,
                    _int(live[i].get("seq")),
                    _text(live[i].get("locator")) or "",
                    _text(live[i].get("text_hash")) or "",
                    _int(live[i].get("chars")),
                    _int(live[i].get("tokens")),
                )
                for i in ids
            ],
        )

    def _replay_shard(self, conn: sqlite3.Connection, rel: str) -> None:
        """Delete the rows that came from ``rel`` and insert its live records again."""
        if rel.startswith(_FRAGMENT_DIR):
            self._replay_fragments(conn, rel)
            return
        is_doc = rel.startswith(_DOC_DIR)
        kind = "doc" if is_doc else "content"
        live: dict[str, dict[str, Any]] = {}
        for record in self._records.read_records(rel):
            if record.kind != kind or _text(record.id) is None:
                continue
            if record.op == "upsert" and record.data is not None:
                live[record.id] = record.data
            else:
                live.pop(record.id, None)
        before = (
            [
                r["content_id"]
                for r in conn.execute("SELECT content_id FROM contents WHERE shard = ?", (rel,))
            ]
            if not is_doc
            else []
        )
        self._delete_shard_rows(conn, rel)
        ids = sorted(live)
        # A hand-edited file could repeat an id that another file already holds: last replay wins.
        if is_doc:
            conn.executemany("DELETE FROM documents WHERE doc_id = ?", [(i,) for i in ids])
        else:
            conn.executemany("DELETE FROM contents WHERE content_id = ?", [(i,) for i in ids])
        conn.executemany(
            "DELETE FROM fields WHERE owner_kind = ? AND owner_id = ?",
            [(kind, i) for i in ids],
        )
        doc_rows: list[tuple[Any, ...]] = []
        version_rows: list[tuple[Any, ...]] = []
        content_rows: list[tuple[Any, ...]] = []
        field_rows: list[tuple[Any, ...]] = []
        for record_id in ids:
            data = live[record_id]
            if is_doc:
                doc_rows.append(_doc_row(record_id, rel, data))
                version_rows += _version_rows(record_id, data)
            else:
                content_rows.append(_content_row(record_id, rel, data))
            field_rows += _field_rows(kind, record_id, rel, data)
        conn.executemany(
            "INSERT INTO documents(doc_id, shard, path, content_id, missing_since, missing_scan, "
            "first_seen_at, first_seen_scan, last_change_kind, last_change_at, last_change_scan, "
            "last_change_from, ignored, excluded, quarantined, trashed, prequal_producer, prequal_at) "
            "VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?, ?)",
            doc_rows,
        )
        conn.executemany(
            "INSERT INTO doc_versions(doc_id, seq, content_id, until, scan) VALUES(?, ?, ?, ?, ?)",
            version_rows,
        )
        conn.executemany(
            "INSERT INTO contents(content_id, shard, size, failed_reason, failed_at, "
            "embedded_json, prequal_producer, prequal_at) VALUES(?, ?, ?, ?, ?, ?, ?, ?)",
            content_rows,
        )
        conn.executemany(
            "INSERT INTO fields(owner_kind, owner_id, name, shard, value_json, source, "
            "confidence, producer, at, basis_content_id, basis_json) "
            "VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            field_rows,
        )
        if not is_doc:
            search.reindex_contents(conn, [*before, *ids])

    def _refresh_ignored(self, conn: sqlite3.Connection) -> int:
        """Recompute ``ignored`` for every document from the current ``.tctignore``. Return how
        many rows changed. An unreadable ``.tctignore`` leaves the column as it is."""
        try:
            matcher = self._ignore()
        except Exception:
            logger.warning("could not load .tctignore; keeping the ignored flags", exc_info=True)
            return 0
        flips = []
        for row in conn.execute("SELECT doc_id, path, ignored FROM documents").fetchall():
            ignored = matcher.is_ignored(row["path"])
            if ignored != bool(row["ignored"]):
                flips.append((1 if ignored else 0, row["doc_id"]))
        conn.executemany("UPDATE documents SET ignored = ? WHERE doc_id = ?", flips)
        return len(flips)

    # -- reading --------------------------------------------------------------------------------

    def dump_projection(self) -> dict[str, list[dict[str, Any]]]:
        """The projection tables as JSON-compatible rows, ordered by primary key.

        ``meta``, ``record_shards`` and the local-only tables are not part of it: this is what
        must be identical after a delete and reopen, and after a ``rebuild``.
        """
        with _mapped(), self._snapshot() as conn:
            return {
                table: [
                    dict(row)
                    for row in conn.execute(
                        f"SELECT * FROM {table} ORDER BY {_PRIMARY_KEYS[table]}"
                    )
                ]
                for table in PROJECTION_TABLES
            }

    def documents_with_state(self, latest_scan: str | None) -> list[dict[str, Any]]:
        """Every document row (ordered by ``doc_id``) plus ``state``, ``duplicate`` and ``from``.

        ``latest_scan`` is the id of the latest completed scan (``History.last("scan")``), or
        ``None`` before the first one. See ``status.py`` for the rules.
        """
        with _mapped(), self._snapshot() as conn:
            rows = [dict(row) for row in conn.execute("SELECT * FROM documents ORDER BY doc_id")]
        return annotate_states(rows, latest_scan)

    def document_with_copies(self, ref: str, latest_scan: str | None) -> list[dict[str, Any]]:
        """The document an id or a path names, first, then the others with the same content (by
        ``doc_id``), as ``documents_with_state`` gives them; empty when there is none. Of several
        documents with this path, the one on disk, else the last."""
        if _text(ref) is None:
            return []
        with _mapped(), self._snapshot() as conn:
            found = conn.execute(
                "SELECT doc_id, content_id FROM documents WHERE doc_id = ?", (ref.upper(),)
            ).fetchone()
            if found is None:
                named = conn.execute(
                    "SELECT doc_id, content_id, missing_since FROM documents WHERE path = ? "
                    "ORDER BY doc_id",
                    (ref,),
                ).fetchall()
                if not named:
                    return []
                found = next((r for r in named if r["missing_since"] is None), named[-1])
            same = conn.execute(
                "SELECT * FROM documents WHERE content_id = ? ORDER BY doc_id",
                (found["content_id"],),
            ).fetchall()
        rows = annotate_states([dict(row) for row in same], latest_scan)
        return sorted(rows, key=lambda row: row["doc_id"] != found["doc_id"])

    def documents_page(
        self, latest_scan: str | None, *, after: str = "", prefix: str = "", limit: int
    ) -> list[dict[str, Any]]:
        """The next ``limit`` documents after the id ``after`` whose path starts with ``prefix``, as
        ``documents_with_state`` gives them, plus ``content_producer`` (the pre-qualification stamp
        of the content)."""
        if _text(after) is None or _text(prefix) is None:
            return []
        with _mapped(), self._snapshot() as conn:
            rows = [
                dict(row)
                for row in conn.execute(
                    "SELECT d.*, c.prequal_producer AS content_producer, "
                    "(SELECT COUNT(*) FROM documents o WHERE o.content_id = d.content_id "
                    "AND o.missing_since IS NULL AND NOT o.ignored) AS copies "
                    "FROM documents d LEFT JOIN contents c ON c.content_id = d.content_id "
                    "WHERE d.doc_id > ? AND substr(d.path, 1, ?) = ? ORDER BY d.doc_id LIMIT ?",
                    (after, len(prefix), prefix, limit),
                )
            ]
        copies = {row["content_id"]: row.pop("copies") for row in rows}
        return annotate_states(rows, latest_scan, copies)

    def field_rows(
        self, documents: Iterable[Mapping[str, Any]] | None = None
    ) -> dict[tuple[str, str], dict[str, dict[str, Any]]]:
        """The stored field values, as ``{(owner_kind, owner_id): {name: row}}``: every one, or those
        of these ``documents`` rows and of their contents.

        ``owner_kind`` is ``doc`` or ``content``; a row has the columns of the ``fields`` table.
        """
        queries: list[tuple[str, list[str]]] = [("SELECT * FROM fields", [])]
        if documents is not None:
            documents = list(documents)
            queries = []
            for kind, key in (("doc", "doc_id"), ("content", "content_id")):
                ids = sorted({row[key] for row in documents})
                marks = ",".join("?" * len(ids))
                sql = f"SELECT * FROM fields WHERE owner_kind = '{kind}' AND owner_id IN ({marks})"
                queries.append((sql, ids))
        owners: dict[tuple[str, str], dict[str, dict[str, Any]]] = {}
        with _mapped(), self._snapshot() as conn:
            for row in (row for sql, ids in queries for row in conn.execute(sql, ids)):
                owners.setdefault((row["owner_kind"], row["owner_id"]), {})[row["name"]] = dict(row)
        return owners


# -- projecting one record ------------------------------------------------------------------------


def _doc_row(doc_id: str, shard: str, data: dict[str, Any]) -> tuple[Any, ...]:
    first, last = _obj(data.get("first_seen")), _obj(data.get("last_change"))
    markers = _obj(data.get("markers"))
    prequal = _obj(data.get("prequal"))
    missing = data.get("missing")
    return (
        doc_id,
        shard,
        _text(data.get("path")) or "",
        _text(data.get("content_id")) or "",
        (_text(_obj(missing).get("at")) or "") if isinstance(missing, dict) else None,
        _text(_obj(missing).get("scan")) if isinstance(missing, dict) else None,
        _text(first.get("at")),
        _text(first.get("scan")),
        _text(last.get("kind")) or "",
        _text(last.get("at")),
        _text(last.get("scan")),
        _text(last.get("from")),
        _flag(markers.get("excluded")),
        _flag(markers.get("quarantined")),
        _flag(markers.get("trashed")),
        _text(prequal.get("producer")),
        _text(prequal.get("at")),
    )


def _version_rows(doc_id: str, data: dict[str, Any]) -> list[tuple[Any, ...]]:
    versions = data.get("versions")
    rows = []
    for seq, version in enumerate(versions if isinstance(versions, list) else []):
        entry = _obj(version)
        rows.append(
            (
                doc_id,
                seq,
                _text(entry.get("content_id")) or "",
                _text(entry.get("until")),
                _text(entry.get("scan")),
            )
        )
    return rows


def _content_row(content_id: str, shard: str, data: dict[str, Any]) -> tuple[Any, ...]:
    failed = _obj(_obj(data.get("markers")).get("failed"))
    embedded = data.get("embedded")
    prequal = _obj(data.get("prequal"))
    return (
        content_id,
        shard,
        _int(data.get("size")),
        _text(failed.get("reason")),
        _text(failed.get("at")),
        None if embedded is None else _json(embedded),
        _text(prequal.get("producer")),
        _text(prequal.get("at")),
    )


def _field_rows(
    owner_kind: str, owner_id: str, shard: str, data: dict[str, Any]
) -> list[tuple[Any, ...]]:
    fields = _obj(data.get("fields"))
    rows = []
    for name in sorted(fields):
        value = _obj(fields[name])
        if _text(name) is None:
            continue
        basis = _obj(value.get("basis"))
        rows.append(
            (
                owner_kind,
                owner_id,
                name,
                shard,
                _json(value.get("value")),
                _text(value.get("source")) or "",
                _real(value.get("confidence")),
                _text(value.get("producer")) or "",
                _text(value.get("at")) or "",
                _text(basis.get("content_id")) or "",
                _json(basis),
            )
        )
    return rows


# -- helpers --------------------------------------------------------------------------------------


def _require_fts5(conn: sqlite3.Connection) -> None:
    """Refuse a SQLite build without FTS5 (``not_supported``): the schema needs it."""
    try:
        conn.execute(FTS5_PROBE)
        conn.execute("DROP TABLE temp.tct_fts5_probe")
    except sqlite3.OperationalError as exc:
        if "no such module" in str(exc).lower():
            raise TctError(
                ErrorCode.not_supported,
                "this Python's SQLite was built without FTS5, which telcontar needs",
                "Use a Python build whose sqlite3 module includes FTS5.",
            ) from exc
        raise


def _set_aside(path: Path, clock: Clock) -> Path:
    """Rename a damaged ``state.db`` and its ``-wal`` and ``-shm`` to ``<name>.corrupt-<stamp>``.

    The sidecars go first, so a failure never leaves a stale ``-wal`` beside a fresh file. An
    earlier set-aside file is never overwritten.
    """
    stamp = clock().astimezone(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    target = path.with_name(f"{path.name}.corrupt-{stamp}")
    number = 1
    while any(os.path.lexists(os.fspath(target) + suffix) for suffix in ("", "-wal", "-shm")):
        number += 1
        target = path.with_name(f"{path.name}.corrupt-{stamp}-{number}")
    try:
        for suffix in ("-wal", "-shm", ""):
            source = os.fspath(path) + suffix
            if os.path.lexists(source):
                os.replace(source, os.fspath(target) + suffix)
    except OSError as exc:
        raise TctError(
            ErrorCode.internal,
            f"the index of this base is damaged and could not be set aside: {exc}",
            f"Move {path.name} (and its -wal and -shm files) out of the way by hand.",
        ) from exc
    logger.warning("index of %s damaged; set aside, rebuilt", path.parent.name)
    return target
