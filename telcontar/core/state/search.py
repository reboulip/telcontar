"""The full-text index (AH7): rows of ``search_fts`` and the query over them.

Six kinds of row, all in the table migration 1 created (``unicode61``, diacritics removed):

* ``content``  — ``ref`` = content id, ``locator`` = field name; the text of a field value. Kept by
  the replay of the content shards (``StateDB``), so a rebuild and a catch-up refresh it.
* ``fragment`` — ``ref`` = content id, ``locator`` = fragment locator; the fragment text. Written the
  first time a text is fragmented (``content_fragments``); a marker ``meta.sf:<content id>`` holds
  the signature of what was indexed, so an unchanged text costs one lookup.
* ``note``     — ``ref`` = ``.tct``-relative path, ``locator`` = ``size:mtime_ns``; a note or the
  memory file, synced by stamp on each search.

* ``ku``       — ``ref`` = content id of the unit's fragment, ``locator`` = the unit id; its statement.
* ``concept`` / ``entity`` — ``ref`` = the node id; labels, aliases and definition. Rejected and merged
  nodes are left out. These three kinds are synced by a signature of their record files.

``refill`` rebuilds all of it after ``kb.rebuild`` cleared the table.

FTS5 cannot filter on an unindexed column without reading the whole index, so ``search_row`` keeps
the row numbers of the ``content`` and ``fragment`` rows: replacing one content costs its own rows.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import unicodedata
from collections.abc import Iterable
from contextlib import AbstractContextManager
from pathlib import Path
from typing import Any

from telcontar.core.clock import now_iso
from telcontar.core.errors import ErrorCode, TctError

MAX_NOTE_BYTES = 256 * 1024
FILLED_KEY = "search_filled_at"
NODES_KEY = "search_nodes_sig"
NODE_FILES = ("ku/", "graph/concepts.jsonl", "graph/entities.jsonl")
NODE_KINDS = ("ku", "concept", "entity")
_MARKER_LINE = re.compile(r"^<!--.*-->[ \t]*$", re.M)
_WORD = re.compile(r"\w")
_ENDING = re.compile(r"(?<=\w{4})(?:ees?|aux|al|ies|y|es|er|en|[sxe])$")
"""Common endings of French, English and German words, on a word without accents.
shortcut: no real stemmer (sent and send, Häuser and Haus stay apart), take one when searches miss."""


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


def _replace_rows(
    conn: sqlite3.Connection, kind: str, ref: str, rows: Iterable[tuple[str, str]]
) -> None:
    """Make ``(locator, text)`` pairs the only rows of ``kind`` and ``ref``."""
    old = conn.execute(
        "SELECT row FROM search_row WHERE kind = ? AND ref = ?", (kind, ref)
    ).fetchall()
    conn.executemany("DELETE FROM search_fts WHERE rowid = ?", old)
    conn.executemany("DELETE FROM search_row WHERE row = ?", old)
    for locator, text in rows:
        added = conn.execute(
            "INSERT INTO search_fts(text, kind, ref, locator) VALUES(?, ?, ?, ?)",
            (text, kind, ref, locator),
        )
        conn.execute(
            "INSERT INTO search_row(row, kind, ref) VALUES(?, ?, ?)", (added.lastrowid, kind, ref)
        )


def reindex_contents(conn: sqlite3.Connection, content_ids: Iterable[str]) -> None:
    """Replace the ``content`` rows of these contents with their current field values."""
    for content_id in sorted(set(content_ids)):
        fields = conn.execute(
            "SELECT name, value_json FROM fields WHERE owner_kind = 'content' AND owner_id = ?",
            (content_id,),
        ).fetchall()
        texts = [(field["name"], _value_text(field["value_json"])) for field in fields]
        _replace_rows(conn, "content", content_id, [row for row in texts if row[1].strip()])


def index_fragments(
    conn: sqlite3.Connection, content_id: str, pieces: list[tuple[str, str, str]]
) -> None:
    """Index ``(locator, text, text_hash)`` pieces of one content unless they are already there."""
    signature = hashlib.sha256("|".join(p[2] for p in pieces).encode()).hexdigest()
    key = f"sf:{content_id}"
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    if row is not None and row["value"] == signature:
        return
    _replace_rows(
        conn,
        "fragment",
        content_id,
        [(locator, _MARKER_LINE.sub("", text)) for locator, text, _ in pieces],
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


_NOTES = (
    "SELECT r.ref, f.locator FROM search_row r JOIN search_fts f ON f.rowid = r.row "
    "WHERE r.kind = 'note'"
)


def notes_changed(state: Any, tct: Path) -> bool:
    """True when a note file is new, changed or gone since it was indexed (a read, no lock)."""
    known = {r["ref"]: r["locator"] for r in state.query(_NOTES)}
    return {ref: stamp for ref, (_, stamp) in _note_stamps(tct).items()} != known


def sync_notes(conn: sqlite3.Connection, tct: Path) -> None:
    """Make the ``note`` rows match the note files (new, changed and removed ones)."""
    known = {row["ref"]: row["locator"] for row in conn.execute(_NOTES)}
    stamps = _note_stamps(tct)
    seen = set(stamps)
    for ref, (path, stamp) in stamps.items():
        if known.get(ref) == stamp:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        _replace_rows(conn, "note", ref, [(stamp, text)])
    for ref in set(known) - seen:
        _replace_rows(conn, "note", ref, [])


def _node_signature(kb: Any) -> str:
    """A fingerprint of the record files the node rows come from (one flush, no record read)."""
    stamps = sorted(
        (rel, stamp)
        for rel, stamp in kb.records.shard_stamps().items()
        if rel.startswith(NODE_FILES)
    )
    return hashlib.sha256(repr(stamps).encode()).hexdigest()


def nodes_changed(kb: Any) -> bool:
    row = kb.state.query("SELECT value FROM meta WHERE key = ?", (NODES_KEY,))
    return not row or row[0]["value"] != _node_signature(kb)


def _node_rows(kb: Any) -> list[tuple[str, str, str, str]]:
    rows = []
    for ku_id, data in kb.records.live("ku"):
        fragment = (data.get("provenance") or {}).get("fragment")
        if data.get("status") == "rejected" or not isinstance(fragment, str):
            continue
        text = " ".join(str(data.get(k) or "") for k in ("statement", "rationale"))
        rows.append((text, "ku", fragment.split("#", 1)[0], ku_id))
    for kind, label_key, alias_key, extra in (
        ("concept", "pref_label", "alt_labels", "definition"),
        ("entity", "name", "aliases", None),
    ):
        for node_id, data in kb.records.live(kind):
            if data.get("status") == "rejected" or data.get("merged_into"):
                continue
            aliases = data.get(alias_key)
            parts = [
                data.get(label_key) or data.get("label"),
                *(aliases if isinstance(aliases, list) else []),
            ]
            if extra:
                parts.append(data.get(extra))
            text = " ".join(p for p in parts if isinstance(p, str))
            if text.strip():
                rows.append((text, kind, node_id, ""))
    return rows


def sync_nodes(kb: Any, conn: sqlite3.Connection) -> None:
    """Replace the ``ku``, ``concept`` and ``entity`` rows with the current records.

    shortcut: a full reindex of these three kinds on any change of their files; per-record deltas
    when a base writes units all day (the graph store has the same shape: rebuild on change).
    """
    signature = _node_signature(kb)
    conn.execute("DELETE FROM search_fts WHERE kind IN ('ku', 'concept', 'entity')")
    conn.executemany(
        "INSERT INTO search_fts(text, kind, ref, locator) VALUES(?, ?, ?, ?)", _node_rows(kb)
    )
    conn.execute(
        "INSERT INTO meta(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (NODES_KEY, signature),
    )


def refill(kb: Any, lock: AbstractContextManager[Any]) -> None:
    """Rebuild the whole index: field values, notes and the fragments of every content that has
    been fragmented. Called after ``kb.rebuild`` and when the index was never filled."""
    from telcontar.core.extraction.fragments import content_fragments

    with lock, kb.state.transaction() as conn:
        conn.execute("DELETE FROM search_fts")
        conn.execute("DELETE FROM search_row")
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
        sync_nodes(kb, conn)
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
    if filled is None and rebuilt is None and _kept_up(kb.state):
        with lock, kb.state.transaction() as conn:  # nothing to refill: just remember it
            conn.execute(
                "INSERT INTO meta(key, value) VALUES(?, ?) ON CONFLICT(key) DO NOTHING",
                (FILLED_KEY, now_iso(kb.clock)),
            )
    elif filled is None or (rebuilt is not None and rebuilt > filled):
        refill(kb, lock)


def _kept_up(state: Any) -> bool:
    """True when the scans already kept the index whole, so a first search need not refill it
    (G3 R-04: a refill of a 2,000-document base took minutes on a laptop). That holds when every
    fragmented content has its ``sf:`` marker, and field values are indexed whenever there are
    any. A state rebuilt from the records (a new machine, a moved ``state.db``) has fragments but
    no marker, and a state from before the index has neither: both still refill."""
    rows = state.query(
        "SELECT NOT EXISTS (SELECT 1 FROM fragments f WHERE NOT EXISTS "
        "(SELECT 1 FROM meta WHERE key = 'sf:' || f.content_id)) AND (NOT EXISTS "
        "(SELECT 1 FROM fields WHERE owner_kind = 'content') OR EXISTS "
        "(SELECT 1 FROM search_fts WHERE kind = 'content')) AS ok"
    )
    return bool(rows[0]["ok"])


def _word_expression(word: str) -> str:
    """``("badgeuses" OR "badgeus"*)``: the word, or any word with the same start. The word itself
    counts twice in the BM25 score, so exact matches come first. Numbers and codes stay exact."""
    plain = "".join(
        c for c in unicodedata.normalize("NFD", word.casefold()) if not unicodedata.combining(c)
    )
    start = _ENDING.sub("", plain)
    if not plain.isalpha() or len(start) < 4:
        return f'"{word}"'
    return f'("{word}" OR "{start}"*)'


def match_expression(query: str, mode: str = "all") -> str:
    """Every word of the query with its other endings, quoted, so FTS5 operators in the text mean
    nothing. ``mode="any"`` joins the words with OR (BM25 still ranks the rows that match most)."""
    terms = [t.replace('"', "") for t in query.split()]
    terms = [t for t in terms if _WORD.search(t)]
    if not terms:
        raise TctError(
            ErrorCode.invalid_argument,
            "the query has no word to search for",
            "Use words or numbers; punctuation alone does not match.",
        )
    return (" OR " if mode == "any" else " AND ").join(_word_expression(t) for t in terms)


def search(state: Any, query: str, limit: int, mode: str = "all") -> list[dict[str, Any]]:
    """The best ``limit`` rows for ``query`` (BM25, ties by ref and locator) that belong to a live
    document (notes belong to the base). Each row has ``kind``, ``ref``, ``locator``, ``snippet``
    and ``score`` (lower is better, as in FTS5)."""
    rows = state.query(
        "SELECT kind, ref, locator, snippet(search_fts, 0, '', '', '…', 48) AS snippet, "
        "bm25(search_fts) AS score FROM search_fts WHERE search_fts MATCH ? AND (kind IN ('note', 'concept', 'entity') "
        "OR EXISTS (SELECT 1 FROM documents d WHERE d.content_id = search_fts.ref "
        "AND d.missing_since IS NULL AND d.trashed = 0)) "
        "ORDER BY score, ref, locator LIMIT ?",
        (match_expression(query, mode), limit),
    )
    return [dict(r) for r in rows]
