"""``kb.migrate``: turn a 1.x ``.organizer/`` folder into a 2.x base (``specs/migration-1x.md``).

The steps are idempotent (every record has a natural key), and a marker file,
``.tct/journal/migration-1x.json``, lists the steps already done, so an interrupted run resumes
where it stopped. Nothing outside ``.tct/`` and ``.organizer*`` is touched: ``.organizer/`` is
renamed, never deleted, and ``_quarantine/`` is not moved (the moves are only computed: the plan
that applies them is Phase 32). ``dry_run`` reads and counts, and writes nothing. The facade runs
``kb.scan`` afterwards, which reconciles the file axis.
"""

from __future__ import annotations

import json
import os
import time
from collections import Counter
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

import telcontar
from telcontar.core.clock import now_iso, parse_iso
from telcontar.core.commands import command
from telcontar.core.context import CallContext
from telcontar.core.documents import ContentRepository, DocumentRepository
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.ids import new_ulid
from telcontar.core.migration import (
    Legacy,
    LegacyDoc,
    old_root,
    read_organizer,
    rebase,
)
from telcontar.core.profiles import Profile, builtin_ids, load_profile
from telcontar.core.provenance import Basis, FieldSource, FieldValue
from telcontar.core.repository.base import KnowledgeBase, creating_in, init_base, open_base
from telcontar.core.repository.history import KIND_MIGRATION
from telcontar.core.repository.jsonl import write_atomic
from telcontar.core.repository.kbtoml import DEFAULT_PROFILE, update_kb_toml
from telcontar.core.repository.layout import LEGACY_DIR, Layout

SCAN_ID = "migrated-1x"
PRODUCER = "telcontar-1.x"
CONFIDENCE = 0.6
KIND_ARCHIVED = "archived_1x"
STEPS = ("init", "records", "logs", "history", "rename")
LEGACY_LOGS = ("egress.jsonl", "tokens.jsonl", "llm-debug.jsonl")
TRASH = ".tct/bin/migrated-1x"


def _after_step(name: str) -> None:
    """Called once a step is done and recorded. Tests replace it to interrupt a run."""


class MigrateParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str
    dry_run: bool = False
    profile: str | None = None


class Move(BaseModel):
    """A ``_quarantine/`` file and where the (not yet approved) plan would put it."""

    source: str
    to: str


class MigrateResult(BaseModel):
    status: Literal["preview", "migrated", "resumed", "nothing_to_do"]
    kb_id: str | None
    root: str
    profile: str | None
    counts: dict[str, int]
    problems: list[str]
    quarantine_plan: Literal["pending", "none"]
    quarantine_moves: list[Move]
    renamed_to: str | None


def choose_profile(types: Counter[str]) -> str:
    """The built-in profile that lists the types of most documents; ``generic`` on a tie."""
    best, best_count, tie = DEFAULT_PROFILE, -1, False
    for name in builtin_ids():
        known = set(load_profile(name).document_type_ids())
        count = sum(n for kind, n in types.items() if kind in known)
        if count > best_count:
            best, best_count, tie = name, count, False
        elif count == best_count:
            tie = True
    return DEFAULT_PROFILE if tie else best


@command("kb.migrate", params=MigrateParams, result=MigrateResult, read_only=False, needs_kb=False)
def kb_migrate(ctx: CallContext, params: MigrateParams) -> MigrateResult:
    """Migrate the 1.x state of a folder to a 2.x base (or preview it, or finish an interrupted run)."""
    root = Path(os.path.abspath(params.path))
    if not root.is_dir():
        raise TctError(ErrorCode.invalid_argument, f"{root} is not an existing folder")
    layout = Layout(root)
    marker_path = layout.journal / "migration-1x.json"
    marker = _read_marker(marker_path)
    organizer = root / LEGACY_DIR
    if marker is not None and not organizer.is_dir():
        return _nothing(root, layout, marker)
    if not organizer.is_dir():
        raise TctError(
            ErrorCode.invalid_argument,
            f"{root} has no 1.x {LEGACY_DIR} folder",
            "Run the command in the folder that 1.x organised.",
        )
    if layout.kb_toml.is_file() and marker is None:
        raise TctError(
            ErrorCode.invalid_argument,
            f"{root} already holds a 2.x base",
            "Move or rename the 2.x base before migrating the 1.x state.",
        )
    legacy = read_organizer(organizer)
    plan = _Plan.build(legacy, root, params.profile)
    if params.dry_run:
        return plan.result("preview", None, None, root, marker)
    return _run(ctx, params, root, layout, organizer, plan, marker)


# -- the plan ------------------------------------------------------------------------------------


class _Plan:
    """What the migration would import, from a read ``Legacy``: no side effect."""

    def __init__(self, legacy: Legacy, root: Path, profile: str) -> None:
        self.legacy = legacy
        self.profile = profile
        self.problems = list(legacy.problems)
        self.docs: list[tuple[str, LegacyDoc]] = []  # (base-relative path, document)
        base = old_root([d.path for d in legacy.documents], legacy.target, root.name)
        seen: set[str] = set()
        for doc in legacy.documents:
            rel = None if base is None else rebase(doc.path, base)
            if rel is None or ".." in rel.split("/") or rel in seen:
                self.problems.append(f"skipped {doc.checksum[:12]}: its path is not below the base")
            else:
                seen.add(rel)
                self.docs.append((rel, doc))
        self.base_parts = base
        self.moves = self._moves(root)

    @classmethod
    def build(cls, legacy: Legacy, root: Path, profile: str | None) -> _Plan:
        if profile is not None and profile not in builtin_ids():
            raise TctError(
                ErrorCode.invalid_argument,
                f"unknown profile {profile!r}",
                f"Built-in profiles: {', '.join(builtin_ids())}.",
            )
        types = Counter(doc.type for doc in legacy.documents if doc.type)
        return cls(legacy, root, profile or choose_profile(types))

    def _moves(self, root: Path) -> list[Move]:
        folder = root / "_quarantine"
        if not folder.is_dir() or self.base_parts is None:
            return []
        origin: dict[str, str] = {}
        for item in (*self.legacy.journal, *self.legacy.archive):
            src, dst = item.get("src"), item.get("dst")
            if isinstance(src, str) and isinstance(dst, str):
                from_rel, to_rel = rebase(src, self.base_parts), rebase(dst, self.base_parts)
                if from_rel and to_rel:
                    origin[to_rel] = from_rel
        moves = []
        for path in sorted(p for p in folder.rglob("*") if p.is_file()):
            rel = path.relative_to(root).as_posix()
            moves.append(Move(source=rel, to=f"{TRASH}/{origin.get(rel, 'unknown/' + path.name)}"))
        return moves

    def counts(self) -> dict[str, int]:
        entities = {
            (kind, name.casefold()) for _, doc in self.docs for name, _, kind in doc.entities
        }
        return {
            "documents": len(self.docs),
            "quarantined": sum(1 for _, d in self.docs if d.status == "quarantined"),
            "archived": sum(1 for _, d in self.docs if d.status == "archived"),
            "entities": len(entities),
            "relations": sum(len(set(doc.entities)) for _, doc in self.docs),
            "events": len(self.legacy.events),
            "archive_entries": len(self.legacy.archive),
            "skipped": len(self.legacy.documents) - len(self.docs),
        }

    def result(
        self,
        status: Literal["preview", "migrated", "resumed", "nothing_to_do"],
        kb_id: str | None,
        renamed: str | None,
        root: Path,
        marker: dict[str, Any] | None,
    ) -> MigrateResult:
        return MigrateResult(
            status=status,
            kb_id=kb_id,
            root=os.fspath(root),
            profile=self.profile,
            counts=self.counts(),
            problems=self.problems,
            quarantine_plan="pending" if self.moves else "none",
            quarantine_moves=self.moves,
            renamed_to=renamed,
        )


# -- the marker ----------------------------------------------------------------------------------


def _read_marker(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _write_marker(path: Path, marker: dict[str, Any]) -> None:
    write_atomic(path, json.dumps(marker, ensure_ascii=False, indent=2).encode("utf-8"))


def _nothing(root: Path, layout: Layout, marker: dict[str, Any]) -> MigrateResult:
    return MigrateResult(
        status="nothing_to_do",
        kb_id=marker.get("kb_id"),
        root=os.fspath(root),
        profile=marker.get("profile"),
        counts=marker.get("counts", {}),
        problems=[],
        quarantine_plan=marker.get("quarantine_plan", "none"),
        quarantine_moves=[Move.model_validate(m) for m in marker.get("quarantine_moves", [])],
        renamed_to=marker.get("renamed_to"),
    )


# -- the run -------------------------------------------------------------------------------------


def _run(
    ctx: CallContext,
    params: MigrateParams,
    root: Path,
    layout: Layout,
    organizer: Path,
    plan: _Plan,
    marker: dict[str, Any] | None,
) -> MigrateResult:
    clock = ctx.engine.clock
    resumed = marker is not None
    marker_path = layout.journal / "migration-1x.json"
    if marker is None:  # written first, so a run interrupted inside ``init_base`` can resume
        marker = {"v": 1, "steps": [], "started": now_iso(clock)}
        with creating_in(root):
            _write_marker(marker_path, marker)
    if not layout.kb_toml.is_file():
        init_base(
            ctx.home,
            root,
            profile=plan.profile,
            clock=clock,
            new_id=new_ulid,
            version=telcontar.__version__,
            user_home=ctx.engine.user_home,
            actor=ctx.actor,
        )
    update_kb_toml(layout.kb_toml, {"migrated_from": "1.x"})
    kb = open_base(
        ctx.home, root, clock=clock, new_id=new_ulid, version=telcontar.__version__, actor=ctx.actor
    )
    try:
        if kb.read_only:
            raise TctError(
                ErrorCode.kb_read_only,
                f"the base is read-only: {kb.read_only_reason}",
                "Close the other telcontar process using it, then run the migration again.",
            )
        profile = load_profile(
            kb.settings.profile, root=root
        )  # a resumed run keeps the first choice
        marker["kb_id"] = kb.settings.kb_id
        marker["profile"] = kb.settings.profile
        marker["counts"] = plan.counts()
        marker["quarantine_plan"] = "pending" if plan.moves else "none"
        marker["quarantine_moves"] = [m.model_dump() for m in plan.moves]
        done: list[str] = marker["steps"]

        def finish(step: str) -> None:
            if step not in done:
                done.append(step)
            _write_marker(marker_path, marker)
            _after_step(step)

        if "init" not in done:
            finish("init")
        if "records" not in done:
            _import_records(kb, plan, profile, clock)
            finish("records")
        if "logs" not in done:
            _copy_logs(organizer, layout)
            if plan.legacy.memory is not None and not (layout.tct / "memory.md").exists():
                write_atomic(layout.tct / "memory.md", plan.legacy.memory.encode("utf-8"))
            finish("logs")
        if "history" not in done:
            _write_history(kb, plan, ctx.actor)
            finish("history")
        if "rename" not in done:
            target = _rename(organizer, clock)
            if target is not None:
                marker["renamed_to"] = target.name
                finish("rename")
            else:
                plan.problems.append(
                    f"{LEGACY_DIR} could not be renamed (in use?); run the migration again"
                )
        kb.state.catch_up()
        return plan.result(
            "resumed" if resumed else "migrated",
            kb.settings.kb_id,
            marker.get("renamed_to"),
            root,
            marker,
        )
    finally:
        kb.close()


def _field(
    value: Any, content_id: str, profile: Profile, name: str, at: str, source_at: str
) -> FieldValue:
    return FieldValue(
        value=value,
        source=FieldSource.migrated_1x,
        confidence=CONFIDENCE,
        basis=Basis(content_id=content_id, profile_version=profile.field_version(name)),
        producer=PRODUCER,
        at=_iso_or(source_at, at),
    )


def _iso_or(text: str, fallback: str) -> str:
    try:
        parse_iso(text)
        return text
    except TctError:
        return fallback


def _import_records(
    kb: KnowledgeBase, plan: _Plan, profile: Profile, clock: Callable[[], datetime]
) -> None:
    now = now_iso(clock)
    docs = DocumentRepository(kb.records, clock=clock)
    contents = ContentRepository(kb.records, clock=clock)
    by_path = docs.index_by_path()
    with kb.records.batch():
        for rel, legacy in plan.docs:
            content_id = f"sha256:{legacy.checksum}"
            existing = contents.get(content_id)
            on_disk = kb.root / rel
            size = (
                on_disk.stat().st_size if on_disk.is_file() else (existing.size if existing else 0)
            )
            contents.ensure(content_id, size=size)
            for name, value in _values(legacy).items():
                contents.set_field(
                    content_id,
                    name,
                    _field(value, content_id, profile, name, now, legacy.last_analyzed),
                )
            doc_id = by_path.get(rel)
            if doc_id is None:
                doc_id = docs.create(rel, content_id, scan=SCAN_ID)
                by_path[rel] = doc_id
            if legacy.status == "quarantined":
                docs.set_marker(doc_id, "quarantined", True)
            at = _iso_or(legacy.last_analyzed, now)
            for entity_name, role, kind in legacy.entities:
                entity_kind = "organisation" if kind in ("org", "organisation") else "person"
                entity_id = f"{entity_kind}:{entity_name.casefold()}"
                kb.records.upsert(
                    "entity",
                    entity_id,
                    {"kind": entity_kind, "name": entity_name, "status": "proposed",
                     "source": "migrated_1x", "at": at},
                )  # fmt: skip
                relation = "AUTHOR_OF" if role == "author" else "MENTIONED_IN"
                kb.records.upsert(
                    "relation",
                    f"{relation}|{role}|{entity_id}|{content_id}",
                    {"type": relation, "role": role, "from": entity_id, "to": content_id,
                     "status": "proposed", "source": "migrated_1x", "at": at},
                )  # fmt: skip
        for event in plan.legacy.events:
            legacy_id = event.get("event_id")
            if isinstance(legacy_id, str) and legacy_id:
                kb.records.upsert(
                    "event",
                    f"1x-{legacy_id}",
                    {"legacy_id": legacy_id, "sentence": event.get("sentence", ""),
                     "date": event.get("date", ""), "status": "proposed",
                     "source": "migrated_1x", "at": _iso_or(str(event.get("created_at")), now)},
                )  # fmt: skip
    kb.records.sync()


def _values(legacy: LegacyDoc) -> dict[str, Any]:
    """The fields a 1.x entry gives. 1.x ``provenance`` ("why it is here") is ``purpose`` in 2.x."""
    authors = [name for name, role, _ in legacy.entities if role == "author"]
    candidates: dict[str, Any] = {
        "title": legacy.title,
        "type": legacy.type,
        "summary": legacy.summary,
        "date": legacy.date,
        "author": authors,
        "purpose": legacy.provenance,
        "attributes_1x": dict(legacy.attributes),
    }
    return {name: value for name, value in candidates.items() if value}


def _copy_logs(organizer: Path, layout: Layout) -> None:
    legacy = layout.journal / "legacy"
    sources = {"journal.jsonl": "journal-1x.jsonl", **{name: name for name in LEGACY_LOGS}}
    for name, target in sources.items():
        if (organizer / name).is_file():
            write_atomic(legacy / target, (organizer / name).read_bytes())
    plans = organizer / "plans"
    if plans.is_dir():
        for path in sorted(p for p in plans.iterdir() if p.is_file()):
            write_atomic(legacy / "plans" / path.name, path.read_bytes())


def _write_history(kb: KnowledgeBase, plan: _Plan, actor: str) -> None:
    seen = _archived_keys(kb)
    for entry in plan.legacy.archive:
        key = (str(entry.get("checksum")), str(entry.get("archived_at")))
        if key not in seen:
            kb.history.append(
                KIND_ARCHIVED,
                actor=actor,
                summary=f"1.x archived: {entry.get('title') or key[0][:12]}",
                data={"checksum": key[0], "archived_at": key[1], "reason": entry.get("reason", "")},
            )
    if not kb.history.query(kinds=[KIND_MIGRATION], limit=1).events:
        counts = plan.counts()
        kb.history.append(
            KIND_MIGRATION,
            actor=actor,
            summary=(
                f"Migrated from 1.x: {counts['documents']} documents, {counts['entities']} "
                f"entities, {counts['events']} events. 1.x operations cannot be undone from 2.x."
            ),
            data={"from": "1.x", "counts": counts},
        )


def _archived_keys(kb: KnowledgeBase) -> set[tuple[str, str]]:
    keys: set[tuple[str, str]] = set()
    cursor = None
    while True:
        page = kb.history.query(kinds=[KIND_ARCHIVED], limit=500, cursor=cursor)
        keys |= {(str(e.data.get("checksum")), str(e.data.get("archived_at"))) for e in page.events}
        cursor = page.next_cursor
        if cursor is None:
            return keys


def _rename(organizer: Path, clock: Callable[[], datetime]) -> Path | None:
    """``.organizer`` becomes ``.organizer.migrated-YYYYMMDD`` (``-2``, ``-3`` if taken). On Windows
    an open file can block the rename: try a few times, then leave it for the next run."""
    stamp = now_iso(clock)[:10].replace("-", "")
    target = organizer.with_name(f"{LEGACY_DIR}.migrated-{stamp}")
    number = 2
    while target.exists():
        target = organizer.with_name(f"{LEGACY_DIR}.migrated-{stamp}-{number}")
        number += 1
    for attempt in range(4):
        try:
            os.rename(organizer, target)
            return target
        except OSError:
            time.sleep(0.2 * attempt)
    return None
