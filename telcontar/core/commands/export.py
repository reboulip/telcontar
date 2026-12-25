"""``kb.export``: write the derived registers, the index and the manifest, on demand.

Into ``.tct/notes/registers/`` they are written directly; anywhere else in the base they go by a
plan the user approves. A register someone edited by hand is left as it is. ``refresh`` looks only at
the registers exported before: what the records now add to them.
"""

from __future__ import annotations

import hashlib
from pathlib import PurePosixPath
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from telcontar.core import registers
from telcontar.core.clock import to_iso
from telcontar.core.commands import command
from telcontar.core.commands.plan import _kb
from telcontar.core.context import CallContext
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.plans import fsops
from telcontar.core.plans.model import MAX_FILE_BYTES, Op, Plan, PlanStore, Trash, WriteFile
from telcontar.core.repository.base import KnowledgeBase
from telcontar.core.repository.jsonl import write_atomic

EVENT = "registers.exported"
FOLDER = "notes/registers"

Name = Literal["decisions", "glossary", "actors", "chronology", "index", "manifest"]
Outcome = Literal["created", "updated", "unchanged", "edited", "busy", "planned", "outdated"]


class ExportParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    registers: list[Name] | None = Field(
        default=None, description="Default: decisions, glossary, actors and chronology."
    )
    folder: str | None = Field(
        default=None,
        max_length=500,
        description="A folder of the base to export into, by a plan. Default: .tct/notes/registers.",
    )
    refresh: bool = Field(
        default=False,
        description="Only the registers exported before, all of them by default: complete those of "
        ".tct/notes/registers, and say which others lack something.",
    )
    rationale: str = Field(default="", max_length=500, description="Why, for the plan.")


class Exported(BaseModel):
    name: Name
    path: str
    outcome: Outcome
    """``outdated``: a register in a folder of the base, which a new export there completes."""
    added: int = 0
    """Lines, new or changed, that the file on disk did not have. An ``edited`` one lacks them."""


class ExportResult(BaseModel):
    files: list[Exported]
    plan_id: str | None = None


def _sha(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _ours(kb: KnowledgeBase) -> dict[str, set[str]]:
    """Every content we wrote, or planned to write, at each path."""
    out: dict[str, set[str]] = {}
    cursor = None
    while True:
        page = kb.history.query(kinds=[EVENT], limit=500, cursor=cursor)
        for event in page.events:
            for path, sha in (event.data.get("files") or {}).items():
                out.setdefault(path, set()).add(sha)
        if not (cursor := page.next_cursor):
            return out


def _record(ctx: CallContext, kb: KnowledgeBase, files: dict[str, str], **data: str) -> None:
    kb.history.append(
        EVENT,
        actor=ctx.actor,
        summary=f"registers exported: {', '.join(sorted(files))}"[:500],
        data={"files": files, **data},
    )


def _folder(value: str) -> str:
    path = PurePosixPath(value.replace("\\", "/"))
    parts = path.parts
    if not parts or path.is_absolute() or ".." in parts or ":" in parts[0]:
        raise TctError(ErrorCode.invalid_argument, f"{value!r} is not a folder of the base")
    if parts[0].casefold() == ".tct":
        raise TctError(
            ErrorCode.invalid_argument,
            "a plan never writes into .tct/",
            "Leave folder out to export into .tct/notes/registers/.",
        )
    return path.as_posix()


@command("kb.export", params=ExportParams, result=ExportResult, read_only=False)
def kb_export(ctx: CallContext, params: ExportParams) -> ExportResult:
    """Export the decisions log, glossary, actors, chronology, index or manifest."""
    kb = _kb(ctx)
    if kb.read_only:
        raise TctError(ErrorCode.kb_read_only, f"the base at {kb.root} is open read-only")
    default = registers.FILES if params.refresh else registers.REGISTERS
    names: list[Name] = list(dict.fromkeys(params.registers or default))  # type: ignore[arg-type]
    lang = kb.settings.lang or ctx.config.language or "en"
    if params.refresh:
        if params.folder is not None:
            raise TctError(ErrorCode.invalid_argument, "refresh takes no folder")
        with ctx.write_lock():
            return _refresh(ctx, kb, names, lang)
    if params.folder is not None:
        return _by_plan(ctx, kb, names, lang, _folder(params.folder), params.rationale)
    with ctx.write_lock():
        return _write(ctx, kb, names, lang)


def _added(kb: KnowledgeBase, name: Name, lang: str, found: bytes, payload: bytes) -> int:
    """How many lines of the register the file lacks. Its date alone is nothing new."""
    if name == "manifest":  # a data file: the index has the same documents
        return 0
    known = {registers.as_of(kb, lang), *found.decode("utf-8", errors="replace").splitlines()}
    return sum(line not in known for line in payload.decode("utf-8").splitlines())


def _refresh(ctx: CallContext, kb: KnowledgeBase, names: list[Name], lang: str) -> ExportResult:
    folder = kb.layout.tct / FOLDER
    there = [name for name in names if (folder / registers.FILES[name]).is_file()]
    out = _write(ctx, kb, there, lang).files if there else []
    by_file = {registers.FILES[name]: name for name in names}
    for rel, hashes in sorted(_ours(kb).items()):  # those exported into a folder of the base
        name = by_file.get(PurePosixPath(rel).name)
        target = kb.root / rel
        if name is None or target.parent == folder or not target.is_file():
            continue
        found = target.read_bytes()
        payload = registers.RENDERERS[name](kb, lang).encode("utf-8")
        if added := _added(kb, name, lang, found, payload):
            outcome: Outcome = "outdated" if _sha(found) in hashes else "edited"
            out.append(Exported(name=name, path=rel, outcome=outcome, added=added))
    return ExportResult(files=out)


def _write(ctx: CallContext, kb: KnowledgeBase, names: list[Name], lang: str) -> ExportResult:
    ours = _ours(kb)
    wrote: dict[str, str] = {}
    folder = kb.layout.tct / FOLDER
    fsops.make_dirs(folder, kb.layout.tct)
    out = []
    for name in names:
        payload = registers.RENDERERS[name](kb, lang).encode("utf-8")
        target = folder / registers.FILES[name]
        rel = target.relative_to(kb.root).as_posix()
        outcome: Outcome = "created"
        added = 0
        if target.exists():
            found = target.read_bytes()
            added = _added(kb, name, lang, found, payload)
            if found == payload:
                outcome = "unchanged"
            elif _sha(found) not in ours.get(rel, set()):
                outcome = "edited"  # someone wrote in it: theirs
            else:
                outcome = "updated"
        if outcome in ("created", "updated"):
            try:
                write_atomic(target, payload)
                wrote[rel] = _sha(payload)
            except PermissionError:  # open in another program, on Windows
                outcome = "busy"
        out.append(Exported(name=name, path=rel, outcome=outcome, added=added))
    if wrote:
        _record(ctx, kb, wrote)
    return ExportResult(files=out)


def _by_plan(
    ctx: CallContext,
    kb: KnowledgeBase,
    names: list[Name],
    lang: str,
    folder: str,
    rationale: str,
) -> ExportResult:
    ops: list[Op] = []
    out = []
    ours = _ours(kb)
    planned: dict[str, str] = {}
    for name in names:
        content = registers.RENDERERS[name](kb, lang)
        path = f"{folder}/{registers.FILES[name]}"
        if len(content.encode("utf-8")) > MAX_FILE_BYTES:
            raise TctError(
                ErrorCode.invalid_argument,
                f"{registers.FILES[name]} is larger than 1 MiB, too large for a plan",
                "Export it into the default folder (leave folder out).",
            )
        target = kb.root / path
        if target.is_file():
            found = target.read_bytes()
            if found == content.encode("utf-8"):
                out.append(Exported(name=name, path=path, outcome="unchanged"))
                continue
            if _sha(found) not in ours.get(path, set()):  # someone wrote in it: theirs
                out.append(Exported(name=name, path=path, outcome="edited"))
                continue
        if target.exists():  # write_file never overwrites: the old one goes to the trash
            ops.append(Trash(path=path, reason="register_replaced"))
        ops.append(WriteFile(path=path, content=content))
        out.append(Exported(name=name, path=path, outcome="planned"))
        planned[path] = _sha(content.encode("utf-8"))
    if not ops:
        return ExportResult(files=out)
    now = to_iso(ctx.now())
    plan = Plan(
        plan_id=kb.new_id(),
        title=f"Export registers into {folder}",
        rationale=rationale or "Registers asked for in this folder.",
        created_at=now,
        created_by=ctx.actor,
        updated_at=now,
        ops=ops,
    )
    PlanStore(kb.layout).save(plan)
    _record(ctx, kb, planned, plan_id=plan.plan_id)
    return ExportResult(files=out, plan_id=plan.plan_id)
