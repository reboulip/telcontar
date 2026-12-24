"""``kb.scan`` through the engine: arguments, concurrency, read-only bases, resume and failure."""

from __future__ import annotations

import shutil
import threading
from pathlib import Path

import pytest

from telcontar.core import commands
from telcontar.core.commands import NoParams
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.repository.kbtoml import update_kb_toml
from telcontar.core.state.scan import ScanResult
from tests.support.scan import (
    base_of,
    build_tree,
    install,
    open_client,
    scan,
    scan_ids,
    scan_result,
    start,
)


def test_kb_scan_is_a_write_command_that_returns_a_job() -> None:
    commands.discover()
    command = commands.get("kb.scan")
    assert command is not None
    assert command.read_only is False and command.task_capable is True and command.needs_kb is True
    assert command.params is NoParams  # full scans only: no arguments
    assert command.result.model_fields.keys() == {"job_id"}
    assert command.summary


async def test_kb_scan_returns_a_job_id_and_the_job_ends_with_the_scan_result(
    tct_home: Path, tmp_path: Path
) -> None:
    base = tmp_path / "base"
    build_tree(base, 4)
    async with open_client(tct_home) as client:
        kb = await start(client, base)
        started = await client.call("kb.scan", {"kb": kb})
        assert set(started) == {"job_id"}
        status = await client.job_wait(started["job_id"], 30)
        assert status["kind"] == "scan" and status["kb"] == kb and status["state"] == "succeeded"
        assert status["progress"]["done"] == status["progress"]["total"]
        result = ScanResult.model_validate(status["result"])
        assert result.scan_id == started["job_id"] and result.counts.new == 4
        assert status["result"]["counts"].keys() == {
            "new",
            "unchanged",
            "modified",
            "moved",
            "missing",
            "ignored",
            "duplicate",
        }
        assert set(status["result"]) == {
            "scan_id",
            "counts",
            "hashed_files",
            "hashed_bytes",
            "prequalified",
            "embedded_reads",
            "cloud_downloaded",
            "cloud_released",
            "skipped",
            "errors",
            "duration_ms",
        }


async def test_kb_scan_takes_no_arguments(tct_home: Path, tmp_path: Path) -> None:
    base = tmp_path / "base"
    build_tree(base, 1)
    async with open_client(tct_home) as client:
        kb = await start(client, base)
        with pytest.raises(TctError) as caught:
            await client.call("kb.scan", {"kb": kb, "subtree": "docs"})
        assert caught.value.code == ErrorCode.invalid_argument


async def test_a_scan_needs_an_open_base(tct_home: Path) -> None:
    async with open_client(tct_home) as client:
        with pytest.raises(TctError) as caught:
            await client.call("kb.scan")
        assert caught.value.code == ErrorCode.kb_not_found


async def test_a_second_scan_while_one_runs_is_job_running(
    tct_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = tmp_path / "base"
    build_tree(base, 4)
    reached, release = threading.Event(), threading.Event()

    def hook(point: str) -> None:
        if point == "walk_done":
            reached.set()
            assert release.wait(30)

    async with open_client(tct_home) as client:
        kb = await start(client, base)
        install(monkeypatch, hook=hook)
        running = (await client.call("kb.scan", {"kb": kb}))["job_id"]
        assert reached.wait(30)
        with pytest.raises(TctError) as caught:
            await client.call("kb.scan", {"kb": kb})
        assert caught.value.code == ErrorCode.job_running
        assert caught.value.data == {"job_id": running}
        with pytest.raises(TctError) as closing:  # the base cannot be closed under a scan either
            await client.close_kb(kb)
        assert closing.value.code == ErrorCode.job_running
        release.set()
        assert (await client.job_wait(running, 30))["state"] == "succeeded"
        again = await client.call("kb.scan", {"kb": kb})  # free again
        assert again["job_id"] != running
        await client.job_wait(again["job_id"], 30)


async def test_a_read_only_base_cannot_be_scanned(tct_home: Path, tmp_path: Path) -> None:
    base = tmp_path / "base"
    build_tree(base, 2)
    async with open_client(tct_home) as client:
        created = await client.call("kb.init", {"path": str(base)})
        update_kb_toml(base / ".tct" / "kb.toml", {"schema": 2})
        opened = await client.open_kb(base)
        assert opened["read_only"] is True
        with pytest.raises(TctError) as caught:
            await client.call("kb.scan", {"kb": created["kb_id"]})
        assert caught.value.code == ErrorCode.kb_read_only


async def test_the_default_engine_scans_with_jobs_kept_in_memory(
    tct_home: Path, tmp_path: Path
) -> None:
    base = tmp_path / "base"
    build_tree(base, 3)
    async with open_client(tct_home, durable=False) as client:
        kb = await start(client, base)
        assert (await scan_result(client, kb))["counts"]["new"] == 3
        assert (await scan_result(client, kb))["counts"]["unchanged"] == 3


async def test_a_failed_scan_is_not_resumed_and_the_next_one_starts_fresh(
    tct_home: Path, tmp_path: Path
) -> None:
    base = tmp_path / "base"
    build_tree(base, 3)
    async with open_client(tct_home) as client:
        kb = await start(client, base)
        (base / ".tctignore").mkdir()
        failed = await scan(client, kb)
        assert failed["state"] == "failed" and failed["error"]["code"] == ErrorCode.kb_invalid
        assert failed["error"]["hint"]
        shutil.rmtree(base / ".tctignore")
        fresh = await scan(client, kb)
        assert fresh["state"] == "succeeded" and fresh["job_id"] != failed["job_id"]
        assert [e for e in scan_ids(base_of(client, kb))] == [fresh["job_id"]]


async def test_a_scan_from_each_caller_records_who_asked(tct_home: Path, tmp_path: Path) -> None:
    base = tmp_path / "base"
    build_tree(base, 2)
    async with open_client(tct_home) as client:
        kb = await start(client, base)
        job = (await client.engine.call("kb.scan", {"kb": kb}, actor="cli"))["job_id"]
        await client.job_wait(job, 30)
        [event] = base_of(client, kb).history.query(kinds=["scan"]).events
        assert event.actor == "cli" and event.data["job_id"] == job
