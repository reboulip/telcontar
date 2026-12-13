"""``GraphStore``: the graph of one base, kept in a local engine and rebuilt from the records.

One thread owns the engine (Relate handles belong to the thread that opened them, and a
directory has one writable handle). Callers on any thread submit work to it, so reads queue
behind writes. The engine opens on first use, and only the process that holds the base's writer
lock ever uses it.

Freshness (ADR-35). The stamps file lists the size and mtime of every record file the graph is
projected from, with the engine, its version and ``GRAPH_SCHEMA``. A read finds any difference
and rebuilds first. A write calls ``apply`` with the records it touched: when those are the only
files that changed, the rows are applied in place and the stamps move on; otherwise nothing
happens and the next read rebuilds. A write never opens the store and never rebuilds it.
"""

from __future__ import annotations

import json
import os
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TypeVar

from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.graph.engine import Engine
from telcontar.core.graph.ontology import GRAPH_SCHEMA
from telcontar.core.graph.projection import Lookup, node_of, project_all, relation_rows
from telcontar.core.repository.jsonl import write_atomic
from telcontar.core.repository.layout import Layout
from telcontar.core.repository.store import RecordStore

T = TypeVar("T")

# The record folders and files the graph is projected from (``records/<first part>/...``).
SOURCES = frozenset({"docs", "contents", "fragments", "ku", "graph", "bundles.jsonl"})


@dataclass(frozen=True)
class RebuildReport:
    nodes: int
    relations: int
    skipped: int


def make_engine(name: str) -> Engine:
    """The engine package loads here and nowhere else (the MCP server must start without it)."""
    try:
        if name == "relate":
            from telcontar.core.graph.engine_relate import RelateEngine

            return RelateEngine()
        if name == "ladybug":
            from telcontar.core.graph.engine_ladybug import LadybugEngine

            return LadybugEngine()
    except ImportError as exc:
        raise TctError(
            ErrorCode.not_supported,
            f"the graph engine {name!r} is not installed",
            "Install telcontar again (relate-db ships with it; ladybug is the 'ladybug' extra), "
            "or set [graph] engine in config.toml.",
            {"engine": name, "error": str(exc)},
        ) from exc
    raise TctError(
        ErrorCode.config_invalid,
        f"unknown graph engine {name!r}",
        "Use 'relate' or 'ladybug' for [graph] engine in config.toml.",
    )


class GraphStore:
    def __init__(
        self,
        records: RecordStore,
        layout: Layout,
        directory: Path,
        engine_name: Callable[[], str],
    ) -> None:
        self._records = records
        self._layout = layout
        self._directory = directory
        self._engine_name = engine_name
        self._executor: ThreadPoolExecutor | None = None
        self._lock = threading.Lock()  # guards the executor's creation and shutdown only
        self._engine: Engine | None = None  # touched on the engine thread only
        self._stored: dict[str, Any] | None = None  # the stamps file, as last read or written
        self._closed = False

    # -- the engine thread ------------------------------------------------------------------------

    def _call(self, work: Callable[[], T]) -> T:
        with self._lock:
            if self._closed:
                raise TctError(ErrorCode.internal, "the graph store is closed")
            if self._executor is None:
                self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="graph")
            executor = self._executor
        return executor.submit(work).result()

    @property
    def engine(self) -> str:
        """The engine named by ``[graph] engine``."""
        return self._engine_name()

    @property
    def is_open(self) -> bool:
        return self._engine is not None

    def _stamps_path(self, name: str) -> Path:
        return self._directory / f"{name}.json"

    def _open(self) -> Engine:
        if self._engine is not None:
            return self._engine
        name = self._engine_name()
        engine = make_engine(name)
        folder = self._directory / name
        try:
            engine.open(folder)
        except Exception:
            # Only the writer-lock holder opens a store, so nobody else can be using this one:
            # set the unreadable files aside, never delete them, and start empty.
            engine = make_engine(name)
            if folder.exists():
                folder.rename(folder.with_name(f"{name}.corrupt-{os.getpid()}-{id(self):x}"))
            engine.open(folder)
            self._stored = None
        else:
            try:
                self._stored = json.loads(self._stamps_path(name).read_text(encoding="utf-8"))
            except (OSError, ValueError):
                self._stored = None
        self._engine = engine
        return engine

    def _current(self) -> dict[str, list[int]]:
        stamps = self._records.shard_stamps()
        return {
            rel: list(stamp) for rel, stamp in stamps.items() if rel.split("/", 1)[0] in SOURCES
        }

    def _is_fresh(self, engine: Engine, current: dict[str, list[int]]) -> bool:
        stored = self._stored
        return (
            stored is not None
            and stored.get("state") == "ready"
            and stored.get("engine") == engine.name
            and stored.get("engine_version") == engine.version()
            and stored.get("schema") == GRAPH_SCHEMA
            and stored.get("records") == current
        )

    def _save(self, engine: Engine, state: str, current: dict[str, list[int]]) -> None:
        self._stored = {
            "state": state,
            "engine": engine.name,
            "engine_version": engine.version(),
            "schema": GRAPH_SCHEMA,
            "records": current,
        }
        write_atomic(
            self._stamps_path(engine.name), json.dumps(self._stored, sort_keys=True).encode()
        )

    def _rebuild(self, engine: Engine) -> RebuildReport:
        # Stamps first, then the records: a write in between leaves a stamp older than the data,
        # so the next read rebuilds once more (harmless). The file says "building" meanwhile, so
        # a crash cannot leave a half-loaded graph that looks fresh.
        current = self._current()
        self._save(engine, "building", {})
        engine.reset()
        projection = project_all(self._records)
        for label, rows in projection.nodes.items():
            engine.create_nodes(label, rows)
        for key, rows in projection.rels.items():
            engine.create_rels(key, rows)
        engine.flush()
        self._save(engine, "ready", current)
        nodes, relations = projection.counts()
        return RebuildReport(nodes, relations, projection.skipped)

    def _fresh(self) -> Engine:
        engine = self._open()
        if not self._is_fresh(engine, self._current()):
            self._rebuild(engine)
        return engine

    # -- public -----------------------------------------------------------------------------------

    def rebuild(self) -> RebuildReport:
        """Rebuild the graph from the records now (``tct rebuild --graph``)."""
        return self._call(lambda: self._rebuild(self._open()))

    def run(
        self,
        cypher: str,
        params: dict[str, Any] | None = None,
        *,
        limit: int | None = None,
        timeout: float | None = 2.0,
    ) -> tuple[list[str], list[list[Any]]]:
        """Run one statement on a fresh graph; read at most ``limit`` rows."""
        return self._call(lambda: self._fresh().run(cypher, params or {}, timeout, limit))

    def explain(self, cypher: str) -> str | None:
        """``r``/``w``/``rw``/``s`` for Relate, ``None`` for an engine that cannot say."""
        return self._call(lambda: self._fresh().explain(cypher))

    def counts(self) -> tuple[int, int]:
        return self._call(lambda: self._fresh().counts())

    def dump(self) -> tuple[list[tuple[Any, ...]], list[tuple[Any, ...]]]:
        return self._call(lambda: self._fresh().dump())

    def invalidate(self) -> None:
        """Make the next read rebuild (for a change the rows cannot follow, like a merge)."""
        if self._engine is not None:
            self._call(lambda: self._save(self._open(), "stale", {}))

    def apply(self, changes: list[tuple[str, str]]) -> bool:
        """Follow records the caller just wrote and flushed, given as ``(kind, id)``. Return
        whether the rows were applied; ``False`` means the next read rebuilds.

        # shortcut: a change to a document, content or fragment file is never applied in place;
        # the next read rebuilds (4-12 s at M). Replay by shard if the dialogue benchmark shows
        # rebuilds during a conversation.
        """
        if self._engine is None:
            return False
        return self._call(lambda: self._apply(changes))

    def _apply(self, changes: list[tuple[str, str]]) -> bool:
        engine = self._open()
        stored = self._stored
        if stored is None or stored.get("state") != "ready":
            return False
        try:
            return self._apply_in_place(engine, stored, changes)
        except Exception:
            # The records are already written. Never fail the caller for the graph: say the rows
            # are behind, so the next read rebuilds (and reports the engine's error if it persists).
            self._save(engine, "stale", {})
            return False

    def _apply_in_place(
        self, engine: Engine, stored: dict[str, Any], changes: list[tuple[str, str]]
    ) -> bool:
        layout = self._layout
        touched = {layout.relative(layout.file_for_id(kind, rid)) for kind, rid in changes}
        current = self._current()
        known = stored.get("records") or {}
        if {rel for rel in current if current[rel] != known.get(rel)} - touched:
            self._save(engine, "stale", {})  # something else changed: the next read rebuilds
            return False
        records = {(kind, rid): self._records.get(kind, rid) for kind, rid in changes}
        for (kind, _), data in records.items():
            # A tombstone, or a merge (relations follow the surviving node): rebuild instead. The
            # file keeps its old stamp as the graph's, but the next write to the same file would
            # look like a plain in-place change, so say it outright.
            if data is None or (
                kind in ("concept", "entity")
                and (data.get("merged_into") or data.get("status") == "merged")
            ):
                self._save(engine, "stale", {})
                return False
        lookup = Lookup(self._records)
        for (kind, rid), data in records.items():
            found = node_of(kind, rid, data or {})
            if found is not None:
                engine.upsert_nodes(found[0], [found[1]])
        for (kind, rid), data in records.items():
            if kind == "ku":
                engine.delete_rels_starting(f"EXTRACTED_FROM:{rid}>")
                engine.delete_rels_starting(f"ABOUT:{rid}>")
                engine.delete_rels_starting(f"REPLACES:{rid}>")
            if kind == "bundle":
                engine.delete_rels_starting(f"MEMBER_OF:{rid}>")
            if kind in ("relation", "contradiction", "ku", "bundle"):
                rows, _ = relation_rows(kind, rid, data or {}, lookup)
                for key, row in rows:
                    engine.upsert_rels(key, [row])
        engine.flush()
        self._save(engine, "ready", current)
        return True

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            executor, self._executor = self._executor, None
        if executor is not None:
            try:
                engine = self._engine
                if engine is not None:
                    executor.submit(engine.close).result()
            finally:
                executor.shutdown()
        self._engine = None
