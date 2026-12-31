"""``job.status`` and ``job.cancel``: the two calls every long operation shares."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ConfigDict

from telcontar.core.commands import command
from telcontar.core.context import CallContext
from telcontar.core.jobs import JobHandler

if TYPE_CHECKING:
    from telcontar.core.engine import Engine

RESUMABLE: dict[str, Callable[[Engine], JobHandler]] = {}
"""Job kinds that resume on their own when a long-lived engine opens their base, by kind.

A kind registers itself here (``kb.scan`` does). A job of any other kind that a stop left
interrupted is recorded as failed instead: nothing could finish it.
"""


class JobIdParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    job_id: str


class JobProgress(BaseModel):
    done: int
    total: int | None = None


class JobInfo(BaseModel):
    """The public record of a job."""

    job_id: str
    kind: str
    kb: str | None = None
    state: str
    progress: JobProgress
    waiting: int = 0
    """Seconds the work waits for a service that limits its rate; 0 when it goes on."""
    result: dict[str, Any] | None = None
    error: dict[str, Any] | None = None
    created_at: str
    started_at: str | None = None
    ended_at: str | None = None


@command("job.status", params=JobIdParams, result=JobInfo, read_only=True, needs_kb=False)
def job_status(ctx: CallContext, params: JobIdParams) -> dict[str, Any]:
    """Return the state, progress and result of a job."""
    return ctx.jobs.status(params.job_id)


@command("job.cancel", params=JobIdParams, result=JobInfo, read_only=False, needs_kb=False)
def job_cancel(ctx: CallContext, params: JobIdParams) -> dict[str, Any]:
    """Ask a job to stop at its next safe point."""
    return ctx.jobs.cancel(params.job_id)
