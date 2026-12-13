"""``kb.export``: write the derived registers, the index and the manifest, on demand.

Into ``.tct/notes/registers/`` they are written directly; anywhere else in the base they go by a
plan the user approves. A register someone edited by hand is left as it is.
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
Outcome = Literal["created", "updated", "unchanged", "edited", "busy", "planned"]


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
    rationale: str = Field(default="", max_length=500, description="Why, for the plan.")


class Exported(BaseModel):
    name: Name
    path: str
    outcome: Outcome


class ExportResult(BaseModel):
    files: list[Exported]
    plan_id: str | None = None


def _sha(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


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
    names: list[Name] = list(dict.fromkeys(params.registers or registers.REGISTERS))  # type: ignore[arg-type]
    lang = kb.settings.lang or ctx.config.language or "en"
    if params.folder is not None:
        return _by_plan(ctx, kb, names, lang, _folder(params.folder), params.rationale)
    with ctx.write_lock():
        return _write(ctx, kb, names, lang)


def _write(ctx: CallContext, kb: KnowledgeBase, names: list[Name], lang: str) -> ExportResult:
    last = kb.history.last(EVENT)
    ours = dict(last.data.get("files") or {}) if last is not None else {}
    folder = kb.layout.tct / FOLDER
    fsops.make_dirs(folder, kb.layout.tct)
    out = []
    changed = False
    for name in names:
        payload = registers.RENDERERS[name](kb, lang).encode("utf-8")
        target = folder / registers.FILES[name]
        rel = target.relative_to(kb.root).as_posix()
        outcome: Outcome = "created"
        if target.exists():
            found = target.read_bytes()
            if found == payload:
                outcome = "unchanged"
            elif ours.get(rel) != _sha(found):
                outcome = "edited"  # someone wrote in it: theirs
            else:
                outcome = "updated"
        if outcome in ("created", "updated"):
            try:
                write_atomic(target, payload)
                changed = True
            except PermissionError:  # open in another program, on Windows
                outcome = "busy"
        if outcome in ("created", "updated", "unchanged"):
            ours[rel] = _sha(payload)
        out.append(Exported(name=name, path=rel, outcome=outcome))
    if changed:
        kb.history.append(
            EVENT,
            actor=ctx.actor,
            summary=f"registers exported: {', '.join(names)}",
            data={"files": ours},
        )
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
        if target.is_file() and target.read_bytes() == content.encode("utf-8"):
            out.append(Exported(name=name, path=path, outcome="unchanged"))
            continue
        if target.exists():  # write_file never overwrites: the old one goes to the trash
            ops.append(Trash(path=path, reason="register_replaced"))
        ops.append(WriteFile(path=path, content=content))
        out.append(Exported(name=name, path=path, outcome="planned"))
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
    return ExportResult(files=out, plan_id=plan.plan_id)
