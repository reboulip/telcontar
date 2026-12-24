"""``kb.allow_folders``: the app's button when Windows protects the folder of a new base, and
``kb.pick_folder``: its button to choose that folder. For the user only: a model never asks Windows
for a permission, nor opens a window."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from telcontar.core.commands import NoParams, command
from telcontar.core.context import CallContext
from telcontar.core.home import TctHome
from telcontar.core.jobs import JobContext, JobHandler
from telcontar.install import folders

ALLOW = "allow_folders"
PICK = "pick_folder"


class AllowParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str
    """The folder that was refused: it becomes a base once Windows allows it."""
    name: str | None = None
    profile: str | None = None


class FolderJob(BaseModel):
    job_id: str


@command("kb.allow_folders", params=AllowParams, result=FolderJob, read_only=False, needs_kb=False)
def kb_allow_folders(ctx: CallContext, params: AllowParams) -> FolderJob:
    """Windows asks the user for the permission (job ``allow_folders``); then this daemon stops, and
    the app opens again on the new base. The job tells of a refusal."""
    ctx.require_user("allowing telcontar in the protected folders")
    ctx.jobs.register(ALLOW, _handler(ctx.home))
    return FolderJob(job_id=ctx.jobs.start(ALLOW, None, params.model_dump()).job_id)


def _handler(home: TctHome) -> JobHandler:
    def handler(job: JobContext) -> dict[str, object]:
        folders.allow(home)
        base = [f"--{key}={job.params[key]}" for key in ("name", "profile") if job.params.get(key)]
        folders.reopen(home, [*base, "--", str(job.params["path"])])
        return {}

    return handler


@command("kb.pick_folder", params=NoParams, result=FolderJob, read_only=True, needs_kb=False)
def kb_pick_folder(ctx: CallContext, params: NoParams) -> FolderJob:
    """Open the folder dialog of the system (Windows). A job, because it stays open as long as the
    user wants, and one at a time; its result is ``{"path": ...}``, null when they cancel."""
    ctx.require_user("choosing a folder in a dialog")
    ctx.jobs.register(PICK, lambda _job: {"path": folders.pick()})
    return FolderJob(job_id=ctx.jobs.start(PICK, None, {}).job_id)
