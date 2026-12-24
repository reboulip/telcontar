"""``kb.allow_folders``: the app's button when Windows protects the folder of a new base. For the user
only: a model never asks Windows for a permission."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from telcontar.core.commands import command
from telcontar.core.context import CallContext
from telcontar.core.home import TctHome
from telcontar.core.jobs import JobContext, JobHandler
from telcontar.install import folders

ALLOW = "allow_folders"


class AllowParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str
    """The folder that was refused: it becomes a base once Windows allows it."""
    name: str | None = None
    profile: str | None = None


class AllowStarted(BaseModel):
    job_id: str


@command(
    "kb.allow_folders", params=AllowParams, result=AllowStarted, read_only=False, needs_kb=False
)
def kb_allow_folders(ctx: CallContext, params: AllowParams) -> AllowStarted:
    """Windows asks the user for the permission (job ``allow_folders``); then this daemon stops, and
    the app opens again on the new base. The job tells of a refusal."""
    ctx.require_user("allowing telcontar in the protected folders")
    ctx.jobs.register(ALLOW, _handler(ctx.home))
    return AllowStarted(job_id=ctx.jobs.start(ALLOW, None, params.model_dump()).job_id)


def _handler(home: TctHome) -> JobHandler:
    def handler(job: JobContext) -> dict[str, object]:
        folders.allow(home)
        base = [f"--{key}={job.params[key]}" for key in ("name", "profile") if job.params.get(key)]
        folders.reopen(home, [*base, "--", str(job.params["path"])])
        return {}

    return handler
