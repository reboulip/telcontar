"""A long-lived engine resumes the jobs a stop left interrupted, and fails the ones that cannot."""

from __future__ import annotations

import asyncio
import threading
from pathlib import Path
from typing import Any

import pytest

from telcontar.core.client import InProcessClient
from telcontar.core.engine import Engine
from telcontar.core.home import TctHome
from telcontar.core.jobs import JobContext
from telcontar.core.state.jobstore import RoutingJobStore
from tests.support.clock import FakeClock
from tests.support.scan import build_tree, install

BATCHES = {"fingerprint_batch": 4, "commit_batch": 2}


def _engine(tct_home: Path, *, auto_resume: bool) -> Engine:
    return Engine(
        TctHome(tct_home),
        clock=FakeClock(),
        job_store=RoutingJobStore(),
        auto_resume=auto_resume,
    )


async def test_stopping_interrupts_a_scan_and_the_next_start_resumes_it(
    tct_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = tmp_path / "base"
    build_tree(base, 8)
    first = _engine(tct_home, auto_resume=True)
    reached = threading.Event()

    def hold_until_stopping(point: str) -> None:
        if point == "fp_batch:1" and not reached.is_set():
            reached.set()
            while not first.jobs._interrupt.is_set():
                threading.Event().wait(0.005)

    install(monkeypatch, hook=hold_until_stopping, **BATCHES)
    async with InProcessClient(engine=first) as client:
        created = await client.call("kb.init", {"path": str(base)})
        await client.open_kb(base)
        job_id = (await client.call("kb.scan", {"kb": created["kb_id"]}))["job_id"]
        assert await asyncio.to_thread(reached.wait, 10)
        await first.aclose(interrupt=True)
        assert first.jobs.status(job_id)["state"] == "interrupted"

    install(monkeypatch, **BATCHES)
    async with InProcessClient(engine=_engine(tct_home, auto_resume=True)) as restarted:
        await restarted.open_kb(base)  # opening the base resumes the scan, no `kb.scan` needed
        status = await restarted.job_wait(job_id, 60)
        assert status["state"] == "succeeded", status["error"]


async def test_a_job_kind_that_cannot_resume_is_failed_when_its_base_opens(
    tct_home: Path, tmp_path: Path
) -> None:
    base = tmp_path / "base"
    base.mkdir()
    first = _engine(tct_home, auto_resume=True)
    started = threading.Event()

    def ghost(ctx: JobContext) -> None:
        started.set()
        while True:
            ctx.raise_if_cancelled()
            threading.Event().wait(0.005)

    async with InProcessClient(engine=first) as client:
        created = await client.call("kb.init", {"path": str(base)})
        await client.open_kb(base)
        first.jobs.register("ghost", ghost)
        job_id = first.jobs.start("ghost", kb=created["kb_id"]).job_id
        assert await asyncio.to_thread(started.wait, 10)
        await first.aclose(interrupt=True)

    async with InProcessClient(engine=_engine(tct_home, auto_resume=True)) as restarted:
        await restarted.open_kb(base)
        status = await restarted.job_status(job_id)
        assert status["state"] == "failed"
        assert "cannot resume" in status["error"]["message"]


async def test_without_auto_resume_the_job_stays_interrupted(
    tct_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = tmp_path / "base"
    build_tree(base, 8)
    first = _engine(tct_home, auto_resume=False)
    reached = threading.Event()

    def hold_until_stopping(point: str) -> None:
        if point == "fp_batch:1" and not reached.is_set():
            reached.set()
            while not first.jobs._interrupt.is_set():
                threading.Event().wait(0.005)

    install(monkeypatch, hook=hold_until_stopping, **BATCHES)
    async with InProcessClient(engine=first) as client:
        created = await client.call("kb.init", {"path": str(base)})
        await client.open_kb(base)
        job_id = (await client.call("kb.scan", {"kb": created["kb_id"]}))["job_id"]
        assert await asyncio.to_thread(reached.wait, 10)
        await first.aclose(interrupt=True)

    async with InProcessClient(engine=_engine(tct_home, auto_resume=False)) as restarted:
        await restarted.open_kb(base)
        assert (await restarted.job_status(job_id))["state"] == "interrupted"


async def test_status_shows_the_progress_of_a_pending_job(tct_home: Path, tmp_path: Path) -> None:
    base = tmp_path / "base"
    base.mkdir()
    engine = _engine(tct_home, auto_resume=False)
    release = threading.Event()
    started = threading.Event()

    def slow(ctx: JobContext) -> None:
        ctx.progress(3, 10)
        started.set()
        release.wait(10)

    async with InProcessClient(engine=engine) as client:
        created = await client.call("kb.init", {"path": str(base)})
        await client.open_kb(base)
        engine.jobs.register("slow", slow)
        job = engine.jobs.start("slow", kb=created["kb_id"])
        assert await asyncio.to_thread(started.wait, 10)
        status: dict[str, Any] = await client.call("kb.status", {"kb": created["kb_id"]})
        release.set()
        engine.jobs.join(job.job_id, timeout=10)
    assert status["jobs"] == [
        {
            "job_id": job.job_id,
            "kind": "slow",
            "state": "running",
            "progress": {"done": 3, "total": 10},
        }
    ]
