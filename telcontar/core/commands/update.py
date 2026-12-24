"""``update.check`` and ``update.apply``: a newer release, for the app (``tct update`` calls
``telcontar.install.update`` itself). For the user only: a model neither makes telcontar call the
network nor installs a program."""

from __future__ import annotations

import time

from pydantic import BaseModel, ConfigDict, Field

from telcontar import __version__
from telcontar.core.commands import NoParams, command
from telcontar.core.context import CallContext
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.home import TctHome
from telcontar.core.jobs import JobContext, JobHandler, JobState
from telcontar.install import update

UPDATE = "update"


class UpdateFound(BaseModel):
    current: str
    latest: str | None
    """The newer version, or null: this one is up to date."""
    url: str | None = None
    how: update.How
    """``msi``: ``update.apply`` installs it. ``uv``: ``command`` does. ``other``: from ``url``."""
    command: str | None = None


@command("update.check", params=NoParams, result=UpdateFound, read_only=True, needs_kb=False)
def update_check(ctx: CallContext, params: NoParams) -> UpdateFound:
    """Ask GitHub for a newer release. Sends nothing about the user."""
    ctx.require_user("looking for an update")
    release, how = update.newest(), update.how_installed()
    if how == "msi" and release and release.msi_url is None:
        how = "other"
    return UpdateFound(
        current=__version__,
        latest=release.version if release else None,
        url=release.url if release else None,
        how=how,
        command=update.UV_COMMAND if how == "uv" else None,
    )


class ApplyParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: str = Field(max_length=50)
    """The version the user saw and chose."""


class UpdateStarted(BaseModel):
    job_id: str


@command("update.apply", params=ApplyParams, result=UpdateStarted, read_only=False, needs_kb=False)
def update_apply(ctx: CallContext, params: ApplyParams) -> UpdateStarted:
    """Download the MSI of that version and run it (job ``update``). It stops this daemon, so a
    success is the end of the connection; the job tells of a failure."""
    ctx.require_user("installing an update")
    if update.how_installed() != "msi":
        raise TctError(
            ErrorCode.not_supported,
            "only an install made by the MSI updates itself",
            f"See {update.PAGES}.",
        )
    busy = (JobState.queued, JobState.running)
    if other := next((job for job in ctx.jobs.jobs() if job["state"] in busy), None):
        raise TctError(
            ErrorCode.job_running,
            f"a {other['kind']} job is running (job {other['job_id']})",
            "Wait for it: the update stops telcontar.",
            {"job_id": other["job_id"]},
        )
    ctx.jobs.register(UPDATE, _handler(ctx.home))
    return UpdateStarted(job_id=ctx.jobs.start(UPDATE, None, {"version": params.version}).job_id)


def _handler(home: TctHome) -> JobHandler:
    def handler(job: JobContext) -> dict[str, object]:
        release = update.newest()
        if release is None or release.version != job.params["version"] or release.msi_url is None:
            raise TctError(
                ErrorCode.invalid_argument,
                f"version {job.params['version']} is not the one to install now",
                "Look for an update again.",
            )

        def progress(done: int, total: int) -> None:
            job.progress(done, total)
            job.raise_if_cancelled()

        process = update.start(home, update.download(home, release, progress))
        # The installer stops this daemon within seconds. While it does not, watch it: a refusal
        # (1625, a policy) or a closed window (1602) leaves the daemon alive to say so.
        while process is not None and process.poll() is None:
            job.raise_if_cancelled()
            time.sleep(0.2)
        if process is not None and process.returncode not in (0, 3010):  # 3010: after a restart
            raise update.failed(
                f"the Windows installer answered {process.returncode}",
                f"Its log is {update.log_file(home)}. You can install {release.url} by hand.",
            )
        return {"version": release.version}

    return handler
