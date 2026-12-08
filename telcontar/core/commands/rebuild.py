"""``kb.rebuild``: recreate the local index (``state.db``) of a base from ``.tct/records/``."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict

from telcontar.core.commands import command
from telcontar.core.context import CallContext
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.jobs import TERMINAL_STATES, JobState
from telcontar.core.repository.base import KnowledgeBase
from telcontar.core.state import search


class KbRebuildParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scope: Literal["index", "graph"] = "index"


class KbRebuildResult(BaseModel):
    scope: str
    shards_replayed: int
    documents: int
    contents: int


@command("kb.rebuild", params=KbRebuildParams, result=KbRebuildResult, read_only=False)
def kb_rebuild(ctx: CallContext, params: KbRebuildParams) -> KbRebuildResult:
    """Clear the local index and rebuild it from the records of the base (in place)."""
    if params.scope != "index":  # before any lock: nothing to wait for
        raise TctError(
            ErrorCode.not_supported,
            f"the {params.scope!r} projection cannot be rebuilt yet",
            "Only scope 'index' exists today; the graph arrives with Phase 34.",
        )
    handle = ctx.kb
    if not isinstance(handle, KnowledgeBase):
        raise TctError(ErrorCode.internal, "an open base has an unexpected type")
    if handle.read_only:
        raise TctError(
            ErrorCode.kb_read_only,
            f"the base at {handle.root} is open read-only",
            "Another process may hold it, or its files come from a newer version.",
        )
    with ctx.write_lock():
        for job in ctx.jobs.jobs(handle.kb_id):
            if JobState(job["state"]) not in TERMINAL_STATES:
                raise TctError(
                    ErrorCode.job_running,
                    f"job {job['job_id']} is still {job['state']} on this base",
                    "Wait for it, or cancel it, then rebuild the index.",
                    {"job_id": job["job_id"]},
                )
        report = handle.state.rebuild(params.scope)
        search.refill(handle, ctx.write_lock())
    return KbRebuildResult(
        scope=params.scope,
        shards_replayed=report.shards_replayed,
        documents=report.documents,
        contents=report.contents,
    )
