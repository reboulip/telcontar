"""``kb.scan``: scan the whole base as a job (start it, or resume the one a crash interrupted)."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from pydantic import BaseModel

from telcontar.core.commands import NoParams, command
from telcontar.core.commands.job import RESUMABLE
from telcontar.core.context import CallContext
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.jobs import JobHandler, JobState
from telcontar.core.repository.base import KnowledgeBase
from telcontar.core.state.cloud import default_cloud_policy
from telcontar.core.state.prequal import prequalify
from telcontar.core.state.scan import scan_handler

if TYPE_CHECKING:
    from telcontar.core.engine import Engine

KIND = "scan"


class ScanStarted(BaseModel):
    """The scan runs as a job: follow it with ``job.status`` (its result is the scan summary)."""

    job_id: str


def _default_handler(engine: Engine) -> JobHandler:
    return scan_handler(engine.resolve_kb, default_cloud_policy(), prequalify=prequalify)


# Builds the handler of the ``scan`` job kind. Tests replace it to inject a crash hook, a fake
# source or a fake cloud policy; nothing else does.
HANDLER_FACTORY: Callable[[Engine], JobHandler] = _default_handler

# The factory is read when called, so a test that replaces ``HANDLER_FACTORY`` also reaches a resume.
RESUMABLE[KIND] = lambda engine: HANDLER_FACTORY(engine)


@command("kb.scan", params=NoParams, result=ScanStarted, read_only=False, task_capable=True)
def kb_scan(ctx: CallContext, params: NoParams) -> ScanStarted:
    """Scan the whole base: walk, hash what changed, update the records. Returns a job id."""
    kb = ctx.kb
    if not isinstance(kb, KnowledgeBase):
        raise TctError(ErrorCode.internal, "an open base has an unexpected type")
    ctx.jobs.register(KIND, HANDLER_FACTORY(ctx.engine))
    scans = [job for job in ctx.jobs.jobs(kb.kb_id) if job["kind"] == KIND]
    busy = any(job["state"] in (JobState.queued, JobState.running) for job in scans)
    interrupted = sorted(job["job_id"] for job in scans if job["state"] == JobState.interrupted)
    if interrupted and not busy:
        job = ctx.jobs.resume(interrupted[-1])  # a crash left it: finish it under the same id
    else:
        # A running scan makes ``start`` raise ``job_running``.
        job = ctx.jobs.start(KIND, kb=kb.kb_id, params={"actor": ctx.actor})
    return ScanStarted(job_id=job.job_id)
