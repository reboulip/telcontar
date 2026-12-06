"""A crashed scan is resumed under the same job id even if the base was opened more than once
between the crash and the next ``kb.scan``."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

import pytest

from telcontar.core.jobs import JobState
from tests.support.scan import CrashAt, build_tree, install, open_client, scan_result, start

BATCHES = {"fingerprint_batch": 4, "commit_batch": 2}


@pytest.fixture(autouse=True)
def _a_crash_prints_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(threading, "excepthook", lambda args: None)


def stable(result: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in result.items() if key not in ("scan_id", "duration_ms")}


async def test_a_second_open_does_not_lose_the_interrupted_scan(
    tct_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clean_base = tmp_path / "clean"
    build_tree(clean_base, 8)
    async with open_client(tct_home) as client:
        kb = await start(client, clean_base)
        install(monkeypatch, **BATCHES)
        clean = await scan_result(client, kb)

    base = tmp_path / "crashed"
    build_tree(base, 8)
    hook = CrashAt("commit_batch:1")
    async with open_client(tct_home) as client:
        kb = await start(client, base)
        install(monkeypatch, hook=hook, **BATCHES)
        killed = (await client.call("kb.scan", {"kb": kb}))["job_id"]
        assert client.engine.jobs.join(killed, timeout=30)
        assert hook.fired.is_set()
    async with open_client(tct_home) as in_between:  # the base is opened once and left alone
        await in_between.open_kb(base)
        assert (await in_between.job_status(killed))["state"] == JobState.interrupted
    async with open_client(tct_home) as restarted:
        await restarted.open_kb(base)
        assert (await restarted.job_status(killed))["state"] == JobState.interrupted
        install(monkeypatch, **BATCHES)
        resumed = await restarted.call("kb.scan", {"kb": kb})
        assert resumed["job_id"] == killed
        status = await restarted.job_wait(killed, 60)
    assert status["state"] == "succeeded", status["error"]
    assert stable(status["result"]) == stable(clean)
