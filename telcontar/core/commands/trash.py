"""``trash.list``, ``trash.restore``, ``trash.purge``, ``trash.old``, ``trash.empty_old``: the trash folder ``.tct/bin/`` and its batches.

Telcontar never deletes: a plan puts files into ``.tct/bin/<plan_id>/``. Restoring and purging are
for a person only (the AI facade has neither tool, and the core refuses any other actor).
Restore never overwrites: a name that is taken gets a suffix. Purge is the only act that deletes. The
app purges only through ``trash.empty_old``: batches over the age set for the base (ADR-47).
"""

from __future__ import annotations

import json
import os
from datetime import timedelta
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from telcontar.core.clock import parse_iso, to_iso
from telcontar.core.commands import NoParams, command
from telcontar.core.context import CallContext
from telcontar.core.documents import DocumentRepository
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.plans import fsops
from telcontar.core.plans.apply import Tree, rel_path
from telcontar.core.repository.base import KnowledgeBase
from telcontar.core.repository.kbtoml import read_kb_toml, update_kb_toml
from telcontar.core.repository.purge import batch_path, count_files, purge_batch
from telcontar.core.safety.collisions import free_path, is_taken


def _kb(ctx: CallContext) -> KnowledgeBase:
    if not isinstance(ctx.kb, KnowledgeBase):
        raise TctError(ErrorCode.internal, "an open base has an unexpected type")
    return ctx.kb


def _manifest(kb: KnowledgeBase, name: str) -> dict[str, Any]:
    try:
        data = json.loads((batch_path(kb.layout, name) / "manifest.json").read_text("utf-8"))
    except OSError, ValueError:
        return {}
    return data if isinstance(data, dict) else {}


class TrashListParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    older_than_days: int | None = Field(default=None, ge=0)


class TrashBatch(BaseModel):
    batch: str
    at: str | None
    reason: str | None
    plan_id: str | None
    entries: int


class TrashList(BaseModel):
    batches: list[TrashBatch]


@command("trash.list", params=TrashListParams, result=TrashList, read_only=True)
def trash_list(ctx: CallContext, params: TrashListParams) -> TrashList:
    """List the trash batches, oldest first (only those older than N days if asked)."""
    kb = _kb(ctx)
    limit = None
    if params.older_than_days is not None:
        limit = to_iso(ctx.now() - timedelta(days=params.older_than_days))
    found = []
    try:
        names = sorted(entry.name for entry in os.scandir(kb.layout.bin) if entry.is_dir())
    except FileNotFoundError:
        names = []
    for name in names:
        manifest = _manifest(kb, name)
        at = manifest.get("at")
        if limit is not None and (not isinstance(at, str) or parse_iso(at) > parse_iso(limit)):
            continue
        entries = manifest.get("entries")
        found.append(
            TrashBatch(
                batch=name,
                at=at if isinstance(at, str) else None,
                reason=manifest.get("reason"),
                plan_id=manifest.get("plan_id"),
                entries=len(entries) if isinstance(entries, list) else 0,
            )
        )
    found.sort(key=lambda b: (b.at or "", b.batch))
    return TrashList(batches=found)


class TrashRestoreParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    batch: str
    path: str | None = Field(default=None, description="Restore only the entry with this path.")


class Restored(BaseModel):
    original: str
    to: str


class TrashRestoreResult(BaseModel):
    batch: str
    restored: list[Restored]
    skipped: int


@command("trash.restore", params=TrashRestoreParams, result=TrashRestoreResult, read_only=False)
def trash_restore(ctx: CallContext, params: TrashRestoreParams) -> TrashRestoreResult:
    """Put the files of a trash batch back where they came from. For the user only."""
    ctx.require_user("restore")
    kb = _kb(ctx)
    folder = batch_path(kb.layout, params.batch)
    manifest = _manifest(kb, params.batch)
    entries = manifest.get("entries")
    if not folder.is_dir() or not isinstance(entries, list):
        raise TctError(
            ErrorCode.invalid_argument,
            f"trash batch {params.batch!r} has no manifest to restore from",
            "List the batches with `tct restore --list`.",
        )
    tree = Tree(DocumentRepository(kb.records, clock=kb.clock))
    scan = kb.new_id()
    restored: list[Restored] = []
    skipped = 0
    for entry in entries:
        original = str(entry.get("original", ""))
        if original.casefold().startswith(".tct/") or (params.path and params.path != original):
            skipped += 1  # repair and sync-conflict batches never go back onto record files
            continue
        stored = str(entry.get("stored", ""))
        parts = stored.replace("\\", "/").split("/")
        if not original or not stored or stored.startswith("/") or ".." in parts or ":" in parts[0]:
            skipped += 1  # a manifest that points outside its batch is not followed
            continue
        there = folder / stored
        if not os.path.lexists(there):
            skipped += 1
            continue
        want = rel_path(kb.root, original)
        target = free_path(want, is_dir=there.is_dir()) if is_taken(want) else want
        fsops.make_dirs(target.parent, kb.root)
        fsops.move_no_clobber(there, target)
        back = target.relative_to(kb.root).as_posix()
        for doc_id, old in (entry.get("doc_paths") or {}).items():
            tree.restored(doc_id, back + old[len(original) :], scan)
        restored.append(Restored(original=original, to=back))
    kb.records.sync()
    kb.state.catch_up()
    kb.history.append(
        "trash.restored",
        actor=ctx.actor,
        summary=f"restored {len(restored)} from trash batch {params.batch}",
        data={"batch": params.batch, "count": len(restored)},
    )
    return TrashRestoreResult(batch=params.batch, restored=restored, skipped=skipped)


class TrashPurgeParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    batches: list[str] = Field(min_length=1, max_length=1000)


class TrashPurgeResult(BaseModel):
    purged: list[str]
    files: int


@command("trash.purge", params=TrashPurgeParams, result=TrashPurgeResult, read_only=False)
def trash_purge(ctx: CallContext, params: TrashPurgeParams) -> TrashPurgeResult:
    """Delete the named trash batches for good. For the user only; the CLI confirms first."""
    ctx.require_user("purge")
    return _purge(ctx, params.batches)


def _purge(ctx: CallContext, names: list[str]) -> TrashPurgeResult:
    kb = _kb(ctx)
    purged: list[str] = []
    files = 0
    try:
        for name in names:
            before = count_files(kb.layout, name)
            try:
                purge_batch(kb.layout, name)
            finally:
                files += before - count_files(kb.layout, name)
            purged.append(name)
    finally:  # a file in use can stop it half way: what is gone is still in the history
        if files or purged:
            kb.history.append(
                "trash.purged",
                actor=ctx.actor,
                summary=f"purged {len(purged)} trash batch(es), {files} file(s)",
                data={"batches": purged, "files": files},
            )
    return TrashPurgeResult(purged=purged, files=files)


class TrashOld(BaseModel):
    days: int
    """The age set for this base; 0: no reminder."""
    batches: list[str]
    files: int


@command("trash.old", params=NoParams, result=TrashOld, read_only=True)
def trash_old(ctx: CallContext, params: NoParams) -> TrashOld:
    """The batches in the trash for longer than the base's limit, and how many files they hold. A
    batch with no date is never one of them."""
    kb = _kb(ctx)
    days = kb.settings.trash_days
    if not days:
        return TrashOld(days=0, batches=[], files=0)
    found = trash_list(ctx, TrashListParams(older_than_days=days)).batches
    names = [batch.batch for batch in found]
    return TrashOld(days=days, batches=names, files=sum(count_files(kb.layout, n) for n in names))


class TrashEmptyOldParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    batches: list[str] = Field(
        min_length=1, max_length=10_000, description="The batches `trash.old` showed the user."
    )


@command("trash.empty_old", params=TrashEmptyOldParams, result=TrashPurgeResult, read_only=False)
def trash_empty_old(ctx: CallContext, params: TrashEmptyOldParams) -> TrashPurgeResult:
    """Delete for good the batches the user was shown, only those still over the base's limit."""
    ctx.require_user("purge")
    old = set(trash_old(ctx, NoParams()).batches)
    return _purge(ctx, [name for name in params.batches if name in old])


class TrashRemindParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    days: int = Field(ge=0, le=36_500, description="30 at least; 0 turns the reminder off.")


class TrashRemind(BaseModel):
    days: int


@command("trash.remind", params=TrashRemindParams, result=TrashRemind, read_only=False)
def trash_remind(ctx: CallContext, params: TrashRemindParams) -> TrashRemind:
    """After how many days the app offers to empty the trash of this base (in ``kb.toml``)."""
    ctx.require_user("changing the reminder of the trash")
    kb = _kb(ctx)
    if kb.read_only:
        raise TctError(ErrorCode.kb_read_only, f"the base at {kb.root} is open read-only")
    with ctx.write_lock():
        update_kb_toml(kb.layout.kb_toml, {"trash": {"remind_days": params.days}})
        kb.settings = read_kb_toml(kb.layout.kb_toml)
    return TrashRemind(days=kb.settings.trash_days)
