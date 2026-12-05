"""``job.status`` and ``job.cancel``: the two calls every long operation shares."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict

from telcontar.core.commands import command
from telcontar.core.context import CallContext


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
