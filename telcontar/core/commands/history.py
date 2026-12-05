"""``kb.log``: read the history of a base (what ``tct log`` and ``tct://kb/log`` show later)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from telcontar.core.commands import command
from telcontar.core.context import CallContext
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.repository.base import KnowledgeBase
from telcontar.core.repository.history import DEFAULT_LIMIT, MAX_LIMIT


class LogParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    since: str | None = None
    until: str | None = None
    kinds: list[str] | None = None
    limit: int = Field(default=DEFAULT_LIMIT, ge=1, le=MAX_LIMIT)
    cursor: str | None = None
    order: Literal["asc", "desc"] = "desc"


class LogEvent(BaseModel):
    v: int
    id: str
    at: str
    by: str
    actor: str
    kind: str
    data: dict[str, Any]
    summary: str


class LogResult(BaseModel):
    events: list[LogEvent]
    next_cursor: str | None = None


@command("kb.log", params=LogParams, result=LogResult, read_only=True, needs_kb=True)
def kb_log(ctx: CallContext, params: LogParams) -> LogResult:
    """List the events of the base history, newest first, with paging and filters."""
    kb = ctx.kb
    if not isinstance(kb, KnowledgeBase):
        raise TctError(ErrorCode.internal, "an open base has an unexpected type")
    page = kb.history.query(
        since=params.since,
        until=params.until,
        kinds=params.kinds,
        limit=params.limit,
        cursor=params.cursor,
        order=params.order,
    )
    return LogResult(
        events=[LogEvent(**event.to_dict()) for event in page.events],
        next_cursor=page.next_cursor,
    )
