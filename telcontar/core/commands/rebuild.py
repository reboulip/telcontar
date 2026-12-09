"""``kb.rebuild``: recreate the local index (``state.db``) and the knowledge graph of a base from
``.tct/records/``. Synchronous: the graph of a medium base rebuilds in seconds."""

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

    scope: Literal["index", "graph", "all"] = "index"


class KbRebuildResult(BaseModel):
    scope: str
    shards_replayed: int | None = None
    documents: int | None = None
    contents: int | None = None
    nodes: int | None = None
    relations: int | None = None
    skipped: int | None = None
    """Records the graph could not project: dangling endpoint, unknown type, forbidden pair."""


@command("kb.rebuild", params=KbRebuildParams, result=KbRebuildResult, read_only=False)
def kb_rebuild(ctx: CallContext, params: KbRebuildParams) -> KbRebuildResult:
    """Rebuild the local index, the graph, or both from the records of the base (in place)."""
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
        result = KbRebuildResult(scope=params.scope)
        if params.scope in ("index", "all"):
            report = handle.state.rebuild()
            search.refill(handle, ctx.write_lock())
            result.shards_replayed = report.shards_replayed
            result.documents = report.documents
            result.contents = report.contents
        if params.scope in ("graph", "all"):
            built = handle.graph.rebuild()
            result.nodes, result.relations, result.skipped = (
                built.nodes,
                built.relations,
                built.skipped,
            )
    return result
