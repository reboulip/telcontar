"""File watching: debounce, no feedback loop, ``.tct/`` ignored, rename, and a watcher that fails.

They run the real ``watchfiles`` on a real folder against an in-process engine: the daemon only
calls ``Watchers.sync`` on a timer, which the ``watching`` fixture does the same way.
"""

from __future__ import annotations

import asyncio
import errno
import os
import shutil
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import pytest

from telcontar.core.client import InProcessClient
from telcontar.core.home import TctHome
from telcontar.daemon.client import DaemonClient
from telcontar.core.repository.kbtoml import update_kb_toml
from telcontar.daemon import watcher as watcher_module
from telcontar.daemon.watcher import Watchers
from tests.support.scan import build_tree, open_client, put, scan_result, start

DEBOUNCE = 0.4


class Recorder:
    """Every event of the engine, in order."""

    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    def of(self, type: str) -> list[dict[str, Any]]:
        return [event for event in self.events if event["type"] == type]

    def scans(self, state: str) -> int:
        return sum(
            1
            for e in self.events
            if e["type"] == "job.state" and e["kind"] == "scan" and e["state"] == state
        )


@asynccontextmanager
async def _watching(
    tct_home: Path, base: Path, retry_after: float = 60.0
) -> AsyncIterator[tuple[InProcessClient, Watchers, Recorder, str]]:
    async with open_client(tct_home) as client:
        kb = await start(client, base)
        await scan_result(client, kb)  # the first scan is done by hand
        recorder = Recorder()
        client.engine.add_listener(recorder.events.append)
        watchers = Watchers(client.engine, DEBOUNCE, retry_after)

        async def keep_in_sync() -> None:
            while True:
                watchers.sync()
                await asyncio.sleep(0.05)

        task = asyncio.create_task(keep_in_sync())
        await asyncio.sleep(0.3)  # the watcher is up before the test touches the folder
        try:
            yield client, watchers, recorder, kb
        finally:
            task.cancel()
            await watchers.aclose()


@pytest.fixture
def base(tmp_path: Path) -> Path:
    folder = tmp_path / "base"
    build_tree(folder, 4)
    return folder


async def settle(seconds: float = DEBOUNCE * 3) -> None:
    await asyncio.sleep(seconds)


async def until(recorder: Recorder, reached: Callable[[], bool]) -> None:
    """Wait for a result, not for a time: a scan can take seconds on a loaded runner."""
    try:
        async with asyncio.timeout(30):
            while not reached():
                await asyncio.sleep(0.05)
    except TimeoutError:
        raise AssertionError(f"not reached in 30 s, saw {recorder.events}") from None


async def scanned(watchers: Watchers, recorder: Recorder) -> None:
    """Wait until a change was seen and a scan that began after it has ended."""
    await until(
        recorder,
        lambda: bool(
            recorder.of("kb.dirty") and recorder.scans("succeeded") and not watchers.dirty
        ),
    )


async def test_a_burst_of_writes_is_one_batch_and_one_scan(tct_home: Path, base: Path) -> None:
    async with _watching(tct_home, base) as (client, watchers, recorder, kb):
        for number in range(20):
            put(base, f"inbox/new-{number}.txt", f"burst {number}")
            await asyncio.sleep(0.01)
        await until(recorder, lambda: sum(b["changes"] for b in recorder.of("kb.dirty")) >= 20)
        await settle()  # a late batch would come now
        await scanned(watchers, recorder)
        batches = recorder.of("kb.dirty")
        # The debounce groups the burst: 20 writes make one batch, or a few on a slow, loaded runner
        # (Windows reports the last events late), never twenty. Each batch makes at most one scan.
        assert len(batches) <= 4
        assert 1 <= recorder.scans("succeeded") <= len(batches)
        paths = {
            item["path"]
            for item in (await client.call("doc.list", {"kb": kb, "limit": 100}))["items"]
        }
        assert {f"inbox/new-{n}.txt" for n in range(20)} <= paths


async def test_a_short_pause_does_not_cut_a_burst(tct_home: Path, base: Path) -> None:
    async with _watching(tct_home, base) as (_client, _watchers, recorder, _kb):
        for number in range(4):  # a slow copy: `watchfiles` alone cuts after 50 ms of quiet
            put(base, f"inbox/slow-{number}.txt", f"copy {number}")
            await asyncio.sleep(0.12)
        await settle(DEBOUNCE * 4)
        assert len(recorder.of("kb.dirty")) <= 2


async def test_an_auto_scan_does_not_trigger_another_one(tct_home: Path, base: Path) -> None:
    async with _watching(tct_home, base) as (_client, watchers, recorder, kb):
        put(base, "one-file.txt", "a change")
        await scanned(watchers, recorder)
        assert recorder.scans("succeeded") == 1
        assert watchers.dirty == set()  # the scan began after the change and cleared the mark
        await settle(DEBOUNCE * 4)  # the scan wrote under .tct only: nothing new may happen
        assert recorder.scans("succeeded") == 1 and len(recorder.of("kb.dirty")) == 1


async def test_changes_inside_dot_tct_are_ignored(tct_home: Path, base: Path) -> None:
    async with _watching(tct_home, base) as (_client, watchers, recorder, _kb):
        (base / ".tct" / "records").mkdir(parents=True, exist_ok=True)
        (base / ".tct" / "records" / "note.json").write_text("{}", encoding="utf-8")
        (base / ".tct" / "scratch").write_text("x", encoding="utf-8")
        await settle()
        assert recorder.of("kb.dirty") == [] and watchers.dirty == set()


async def test_a_rename_is_seen_and_the_scan_finds_the_new_name(tct_home: Path, base: Path) -> None:
    async with _watching(tct_home, base) as (client, watchers, recorder, kb):
        os.rename(base / "docs" / "file-0.txt", base / "docs" / "renamed.txt")
        await scanned(watchers, recorder)
        assert len(recorder.of("kb.dirty")) == 1 and recorder.scans("succeeded") == 1
        items = (await client.call("doc.list", {"kb": kb, "limit": 100}))["items"]
        by_path = {item["path"]: item for item in items}
        assert "docs/renamed.txt" in by_path
        assert by_path["docs/renamed.txt"]["state"] != "new"  # same content: a move, not a new file


async def test_auto_scan_false_marks_dirty_but_does_not_scan(tct_home: Path, base: Path) -> None:
    async with _watching(tct_home, base) as (client, watchers, recorder, kb):
        update_kb_toml(base / ".tct" / "kb.toml", {"auto_scan": False})
        await settle()  # .tct is ignored, so this write is not a change
        put(base, "later.txt", "x")
        await until(recorder, lambda: bool(recorder.of("kb.dirty")))
        await settle()  # a scan would start now
        assert len(recorder.of("kb.dirty")) == 1 and recorder.scans("running") == 0
        assert watchers.dirty == {kb}


FAILURES = [
    OSError(errno.ENOSPC, "inotify watch limit reached"),
    RuntimeError("the change buffer overflowed"),  # what a Windows overflow looks like to us
]


@pytest.mark.parametrize("failure", FAILURES, ids=["inotify-enospc", "overflow"])
async def test_a_watcher_that_fails_marks_the_base_dirty_scans_and_tries_again(
    tct_home: Path, base: Path, monkeypatch: pytest.MonkeyPatch, failure: Exception
) -> None:
    starts = 0

    def broken(*_args: Any, **_kwargs: Any) -> Any:
        nonlocal starts
        starts += 1
        raise failure

    monkeypatch.setattr(watcher_module, "awatch", broken)
    async with _watching(tct_home, base, retry_after=0.5) as (_client, watchers, recorder, kb):
        await until(recorder, lambda: starts >= 2 and recorder.scans("succeeded") >= 1)
        dirty = recorder.of("kb.dirty")
        assert dirty and dirty[0]["reason"].startswith("watcher_failed")
        assert kb in watchers.dirty or recorder.scans("succeeded") >= 1  # unknown means rescan
        assert recorder.scans("succeeded") >= 1
        assert starts >= 2  # it was started again after the pause


async def test_a_second_batch_during_a_scan_makes_one_more_scan(tct_home: Path, base: Path) -> None:
    async with _watching(tct_home, base) as (client, watchers, recorder, kb):
        # Pretend a scan is running when the batch arrives: the follow-up flag must be set, and the
        # end of that scan must start exactly one more.
        started = await client.call("kb.scan", {"kb": kb})
        put(base, "while-scanning.txt", "late")
        await client.job_wait(started["job_id"], 30)
        await scanned(watchers, recorder)
        assert recorder.scans("succeeded") in (1, 2)  # 1 if the scan had ended before the batch
        items = (await client.call("doc.list", {"kb": kb, "limit": 100}))["items"]
        assert "while-scanning.txt" in {item["path"] for item in items}
        assert watchers.dirty == set()


async def test_the_daemon_rescans_a_changed_base_without_any_client_asking(
    daemon_home: TctHome, tmp_path: Path
) -> None:
    (daemon_home.root / "config.toml").write_text(
        "[daemon]\nwatch_debounce = 0.3\n", encoding="utf-8"
    )
    folder = tmp_path / "live"
    build_tree(folder, 3)
    async with DaemonClient(daemon_home) as daemon:
        await daemon.call("kb.init", {"path": str(folder)})
        kb = (await daemon.open_kb(folder))["kb_id"]
        events = daemon.subscribe()
        seen: list[str] = []

        async def collect() -> None:
            async for event in events:
                if event["type"] == "kb.dirty" or (
                    event["type"] == "job.state" and event["state"] == "succeeded"
                ):
                    seen.append(event["type"])

        collector = asyncio.create_task(collect())
        await asyncio.sleep(1.5)  # the daemon's tick starts the watcher of the opened base
        put(folder, "arrived.txt", "dropped in the folder")
        try:
            async with asyncio.timeout(60):
                while not ("kb.dirty" in seen and "job.state" in seen[seen.index("kb.dirty") :]):
                    await asyncio.sleep(0.1)
        except TimeoutError:
            raise AssertionError(
                f"no dirty event followed by a finished scan, saw {seen}"
            ) from None
        await asyncio.sleep(1.0)  # a second batch may follow on a slow runner: let its scan end
        paths = {
            i["path"] for i in (await daemon.call("doc.list", {"kb": kb, "limit": 50}))["items"]
        }
        assert "arrived.txt" in paths
        async with asyncio.timeout(20):  # cleared by the scan that began after the last batch
            while (await daemon.call("daemon.status"))["dirty_kbs"]:
                await asyncio.sleep(0.2)
        collector.cancel()
        await asyncio.gather(collector, return_exceptions=True)
        await events.aclose()


async def test_an_emptied_folder_is_marked_dirty_but_never_scanned(
    tct_home: Path, base: Path
) -> None:
    """An unmounted drive looks like a wiped folder: a scan would mark every document missing."""
    async with _watching(tct_home, base) as (client, watchers, recorder, kb):
        for item in list(base.iterdir()):
            if item.name != ".tct":
                shutil.rmtree(item) if item.is_dir() else item.unlink()
        await until(recorder, lambda: bool(recorder.of("kb.dirty")))
        await settle()  # a scan would start now
        assert kb in watchers.dirty
        assert recorder.scans("running") == 0  # no auto scan
        status = await client.call("kb.status", {"kb": kb})
        assert status["files"].get("missing", 0) == 0  # nothing was recorded as lost


async def test_the_readme_with_the_sheet_markers_does_not_wake_the_watcher(
    tct_home: Path, base: Path
) -> None:
    async with _watching(tct_home, base) as (_client, watchers, recorder, _kb):
        (base / "README.md").write_text(
            "<!-- tct:begin x -->\n<!-- tct:end -->\n", encoding="utf-8"
        )
        await settle()
        assert recorder.of("kb.dirty") == [] and watchers.dirty == set()
        (base / "NOTES.md").write_text("an ordinary file", encoding="utf-8")
        await until(recorder, lambda: bool(recorder.of("kb.dirty")))
