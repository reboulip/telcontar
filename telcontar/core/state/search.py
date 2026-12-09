"""The full-text index (AH7): rows of ``search_fts`` and the query over them.

Three kinds of row, all in the table migration 1 created (``unicode61``, diacritics removed):

* ``content``  — ``ref`` = content id, ``locator`` = field name; the text of a field value. Kept by
  the replay of the content shards (``StateDB``), so a rebuild and a catch-up refresh it.
* ``fragment`` — ``ref`` = content id, ``locator`` = fragment locator; the fragment text. Written the
  first time a text is fragmented (``content_fragments``); a marker ``meta.sf:<content id>`` holds
  the signature of what was indexed, so an unchanged text costs one lookup.
* ``note``     — ``ref`` = ``.tct``-relative path, ``locator`` = ``size:mtime_ns``; a note or the
  memory file, synced by stamp on each search.

``refill`` rebuilds all of it after ``kb.rebuild`` cleared the table.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from collections.abc import Iterable
from contextlib import AbstractContextManager
from pathlib import Path
from typing import Any

from telcontar.core.clock import now_iso
from telcontar.core.errors import ErrorCode, TctError

MAX_NOTE_BYTES = 256 * 1024
FILLED_KEY = "search_filled_at"
_MARKER_LINE = re.compile(r"^<!--.*-->[ \t]*$", re.M)
_WORD = re.compile(r"\w")


def _value_text(value_json: str) -> str:
    try:
        value = json.loads(value_json)
    except ValueError:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return " ".join(item for item in value if isinstance(item, str))
    return ""


def reindex_contents(conn: sqlite3.Connection, content_ids: Iterable[str]) -> None:
    """Replace the ``content`` rows of these contents with their current field values.

    shortcut: the delete scans the whole index (FTS5 cannot filter on an unindexed column), so a
    catch-up over many shards is quadratic; add a rowid side table when that shows in a profile.
    """
    ids = sorted(set(content_ids))
    conn.executemany(
        "DELETE FROM search_fts WHERE kind = 'content' AND ref = ?", [(i,) for i in ids]
    )
    rows = []
    for content_id in ids:
        for field in conn.execute(
            "SELECT name, value_json FROM fields WHERE owner_kind = 'content' AND owner_id = ?",
            (content_id,),
        ):
            text = _value_text(field["value_json"])
            if text.strip():
                rows.append((text, "content", content_id, field["name"]))
    conn.executemany("INSERT INTO search_fts(text, kind, ref, locator) VALUES(?, ?, ?, ?)", rows)


def index_fragments(
    conn: sqlite3.Connection, content_id: str, pieces: list[tuple[str, str, str]]
) -> None:
    """Index ``(locator, text, text_hash)`` pieces of one content unless they are already there."""
    signature = hashlib.sha256("|".join(p[2] for p in pieces).encode()).hexdigest()
    key = f"sf:{content_id}"
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    if row is not None and row["value"] == signature:
        return
    conn.execute("DELETE FROM search_fts WHERE kind = 'fragment' AND ref = ?", (content_id,))
    conn.executemany(
        "INSERT INTO search_fts(text, kind, ref, locator) VALUES(?, 'fragment', ?, ?)",
        [(_MARKER_LINE.sub("", text), content_id, locator) for locator, text, _ in pieces],
    )
    conn.execute(
        "INSERT INTO meta(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, signature),
    )


def _note_files(tct: Path) -> list[Path]:
    files = [tct / "memory.md"]
    folder = tct / "notes"
    if folder.is_dir() and not folder.is_symlink():
        files += sorted(folder.glob("*.md"))
    return [p for p in files if p.is_file() and not p.is_symlink()]


def _note_stamps(tct: Path) -> dict[str, tuple[Path, str]]:
    """``{ref: (file, stamp)}`` of the note files small enough to index."""
    stamps = {}
    for path in _note_files(tct):
        info = path.stat()
        if info.st_size <= MAX_NOTE_BYTES:
            stamps[path.relative_to(tct.parent).as_posix()] = (
                path,
                f"{info.st_size}:{info.st_mtime_ns}",
            )
    return stamps


def notes_changed(state: Any, tct: Path) -> bool:
    """True when a note file is new, changed or gone since it was indexed (a read, no lock)."""
    known = {
        r["ref"]: r["locator"]
        for r in state.query("SELECT ref, locator FROM search_fts WHERE kind = 'note'")
    }
    return {ref: stamp for ref, (_, stamp) in _note_stamps(tct).items()} != known


def sync_notes(conn: sqlite3.Connection, tct: Path) -> None:
    """Make the ``note`` rows match the note files (new, changed and removed ones)."""
    known = {
        row["ref"]: row["locator"]
        for row in conn.execute("SELECT ref, locator FROM search_fts WHERE kind = 'note'")
    }
    stamps = _note_stamps(tct)
    seen = set(stamps)
    for ref, (path, stamp) in stamps.items():
        if known.get(ref) == stamp:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        conn.execute("DELETE FROM search_fts WHERE kind = 'note' AND ref = ?", (ref,))
        conn.execute(
            "INSERT INTO search_fts(text, kind, ref, locator) VALUES(?, 'note', ?, ?)",
            (text, ref, stamp),
        )
    for ref in set(known) - seen:
        conn.execute("DELETE FROM search_fts WHERE kind = 'note' AND ref = ?", (ref,))


def refill(kb: Any, lock: AbstractContextManager[Any]) -> None:
    """Rebuild the whole index: field values, notes and the fragments of every content that has
    been fragmented. Called after ``kb.rebuild`` and when the index was never filled."""
    from telcontar.core.extraction.fragments import content_fragments

    with lock, kb.state.transaction() as conn:
        conn.execute("DELETE FROM search_fts")
        conn.execute("DELETE FROM meta WHERE key LIKE 'sf:%'")
        reindex_contents(
            conn,
            [
                r["owner_id"]
                for r in conn.execute(
                    "SELECT DISTINCT owner_id FROM fields WHERE owner_kind = 'content'"
                )
            ],
        )
        sync_notes(conn, kb.layout.tct)
        wanted = [
            r["content_id"] for r in conn.execute("SELECT DISTINCT content_id FROM fragments")
        ]
    for content_id in wanted:  # indexes through the hook of content_fragments
        content_fragments(kb, content_id, lock)
    with lock, kb.state.transaction() as conn:
        conn.execute(
            "INSERT INTO meta(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (FILLED_KEY, now_iso(kb.clock)),
        )


def ensure_filled(kb: Any, lock: AbstractContextManager[Any]) -> None:
    """Fill the index when it never was, or when a rebuild happened since."""
    meta = {
        r["key"]: r["value"]
        for r in kb.state.query(
            "SELECT key, value FROM meta WHERE key IN (?, 'last_rebuild_at')", (FILLED_KEY,)
        )
    }
    filled = meta.get(FILLED_KEY)
    rebuilt = meta.get("last_rebuild_at")
    if filled is None or (rebuilt is not None and rebuilt > filled):
        refill(kb, lock)


def match_expression(query: str) -> str:
    """``"a" "b"``: every word of the query, quoted, so FTS5 operators in the text mean nothing."""
    terms = [t.replace('"', "") for t in query.split()]
    terms = [t for t in terms if _WORD.search(t)]
    if not terms:
        raise TctError(
            ErrorCode.invalid_argument,
            "the query has no word to search for",
            "Use words or numbers; punctuation alone does not match.",
        )
    return " ".join(f'"{t}"' for t in terms)


def search(state: Any, query: str, limit: int) -> list[dict[str, Any]]:
    """The best ``limit`` rows for ``query`` (BM25, ties by ref and locator) that belong to a live
    document (notes belong to the base). Each row has ``kind``, ``ref``, ``locator``, ``snippet``
    and ``score`` (lower is better, as in FTS5)."""
    rows = state.query(
        "SELECT kind, ref, locator, snippet(search_fts, 0, '', '', '…', 24) AS snippet, "
        "bm25(search_fts) AS score FROM search_fts WHERE search_fts MATCH ? AND (kind = 'note' "
        "OR EXISTS (SELECT 1 FROM documents d WHERE d.content_id = search_fts.ref "
        "AND d.missing_since IS NULL AND d.trashed = 0)) "
        "ORDER BY score, ref, locator LIMIT ?",
        (match_expression(query), limit),
    )
    return [dict(r) for r in rows]
