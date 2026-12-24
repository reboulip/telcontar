"""``note.save`` and ``kb.memory``: notes and the working memory of a base (MEC-15).

A note is a new file ``.tct/notes/<name>.md`` (never overwritten: a taken name gets a suffix). The
memory is ``.tct/memory.md``: ``note.save`` appends a dated entry to it, nothing rewrites or
removes an entry (a person edits the file by hand). Both are small by design: a durable
instruction or a synthesis, not a document store.
"""

from __future__ import annotations

import os
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from telcontar.core.commands import command
from telcontar.core.context import CallContext
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.plans import fsops
from telcontar.core.repository.base import KnowledgeBase
from telcontar.core.safety.collisions import free_path

MAX_NOTE_BYTES = 256 * 1024
MAX_ENTRY_CHARS = 4000
MAX_MEMORY_BYTES = 256 * 1024
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._ -]{0,99}")


def _kb(ctx: CallContext) -> KnowledgeBase:
    if not isinstance(ctx.kb, KnowledgeBase):
        raise TctError(ErrorCode.internal, "an open base has an unexpected type")
    return ctx.kb


class NoteSaveParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["note", "memory"] = Field(
        description="`note`: a new file in .tct/notes/. `memory`: a durable instruction or "
        "decision, added to .tct/memory.md."
    )
    text: str = Field(min_length=1, max_length=MAX_NOTE_BYTES)
    name: str | None = Field(
        default=None, max_length=100, description="Note name without folders (kind note only)."
    )


class NoteSaved(BaseModel):
    kind: Literal["note", "memory"]
    path: str
    chars: int


@command("note.save", params=NoteSaveParams, result=NoteSaved, read_only=False)
def note_save(ctx: CallContext, params: NoteSaveParams) -> NoteSaved:
    """Save a note, or add a durable entry to the base memory. Never overwrites."""
    kb = _kb(ctx)
    day = ctx.now().date().isoformat()
    with ctx.write_lock():
        if params.kind == "memory":
            rel = _add_memory(kb, params.text, day, ctx.actor)
            kb.history.append(
                "memory.added",
                actor=ctx.actor,
                summary=f"memory entry added ({len(params.text)} characters)",
                data={"chars": len(params.text)},
            )
        else:
            rel = _add_note(kb, params.text, params.name or f"note-{day}")
            kb.history.append(
                "note.saved",
                actor=ctx.actor,
                summary=f"note saved: {rel}",
                data={"path": rel, "chars": len(params.text)},
            )
    return NoteSaved(kind=params.kind, path=rel, chars=len(params.text))


def _add_note(kb: KnowledgeBase, text: str, name: str) -> str:
    stem = name.removesuffix(".md")
    if not NAME.fullmatch(stem) or stem.endswith((".", " ")) or ".." in stem:
        raise TctError(
            ErrorCode.invalid_argument,
            f"{name!r} is not a plain note name",
            "Use letters, digits, spaces, dots, dashes and underscores; no folders.",
        )
    payload = text.encode("utf-8")
    if len(payload) > MAX_NOTE_BYTES:
        raise TctError(ErrorCode.invalid_argument, "a note is at most 256 KiB")
    folder = kb.layout.tct / "notes"
    fsops.make_dirs(folder, kb.layout.tct)
    target = free_path(folder / f"{stem}.md")
    fsops.write_new(target, payload)
    return target.relative_to(kb.root).as_posix()


def _add_memory(kb: KnowledgeBase, text: str, day: str, actor: str) -> str:
    if len(text) > MAX_ENTRY_CHARS:
        raise TctError(
            ErrorCode.invalid_argument,
            f"a memory entry is at most {MAX_ENTRY_CHARS} characters",
            "Keep the memory for durable instructions and decisions; save the rest as a note.",
        )
    path = kb.layout.tct / "memory.md"
    size = path.stat().st_size if path.is_file() else 0
    entry = f"\n## {day} · {actor}\n\n{text.strip()}\n"
    if size + len(entry.encode("utf-8")) > MAX_MEMORY_BYTES:
        raise TctError(
            ErrorCode.invalid_argument,
            "the memory file is full (256 KiB)",
            "Ask the user to tidy .tct/memory.md by hand.",
        )
    with path.open("ab") as handle:
        handle.write(entry.encode("utf-8"))
        handle.flush()
        os.fsync(handle.fileno())
    return path.relative_to(kb.root).as_posix()


class MemoryParams(BaseModel):
    model_config = ConfigDict(extra="forbid")


class MemoryResult(BaseModel):
    text: str
    chars: int


@command("kb.memory", params=MemoryParams, result=MemoryResult, read_only=True)
def kb_memory(ctx: CallContext, params: MemoryParams) -> MemoryResult:
    """The working memory of the base (`.tct/memory.md`): durable instructions and decisions."""
    path = _kb(ctx).layout.tct / "memory.md"
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        text = ""
    return MemoryResult(text=text, chars=len(text))
