"""Crash injection: kill the scanner at every durable boundary, restart the engine, resume the scan
and compare the result with a scan that was never interrupted."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

import pytest

from telcontar.core.client import InProcessClient
from telcontar.core.jobs import JobContext
from telcontar.core.state.scan import PrequalContext, PrequalOutcome
from telcontar.core.documents import ContentRepository, DocumentRepository, Prequal
from tests.support.scan import (
    CrashAt,
    RecordingCloud,
    base_of,
    build_tree,
    install,
    listing,
    mutate_tree,
    normalized_projection,
    open_client,
    recording_hook,
    scan_ids,
    scan_result,
    source_factory,
    start,
    table_count,
)

BATCHES = {"fingerprint_batch": 4, "commit_batch": 2}
# first scan: 8 new files; second scan: 9 files seen, 6 changes.
POINTS = [
    "walk_done",
    "fp_batch:1",
    "fp_batch:3",
    "classify_done",
    "commit_batch:1",
    "commit_batch:3",
    "commit_done",
    "catch_up_done",
    "prequal_done",
    "index_done",
    "history_appended",
    "result_checkpointed",
    "scan_work_cleared",
]


@pytest.fixture(autouse=True)
def _a_crash_prints_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(threading, "excepthook", lambda args: None)


def stable(result: dict[str, Any]) -> dict[str, Any]:
    """The part of a scan result two runs of the same scan must share."""
    return {key: value for key, value in result.items() if key not in ("scan_id", "duration_ms")}


async def crash_and_resume(
    client: InProcessClient,
    tct_home: Path,
    base: Path,
    kb: str,
    monkeypatch: pytest.MonkeyPatch,
    point: str,
    **options: Any,
) -> dict[str, Any]:
    """Run a scan that dies at ``point``, restart the engine, and resume. Return the resumed job."""
    hook = CrashAt(point)
    install(monkeypatch, hook=hook, **BATCHES, **options)
    killed = (await client.call("kb.scan", {"kb": kb}))["job_id"]
    assert client.engine.jobs.join(killed, timeout=30)
    assert hook.fired.is_set(), f"the scanner never reached {point}"
    assert client.engine.jobs.status(killed)["state"] == "running"  # a crash records nothing
    await client.aclose()  # the process is gone; the writer lock goes with it
    async with open_client(tct_home) as restarted:
        await restarted.open_kb(base)
        assert (await restarted.job_status(killed))["state"] == "interrupted"
        install(monkeypatch, **BATCHES, **options)
        resumed = await restarted.call("kb.scan", {"kb": kb})
        assert resumed["job_id"] == killed  # the same job, from its checkpoint
        status = await restarted.job_wait(killed, 60)
        assert status["state"] == "succeeded", status["error"]
        status["_final"] = await final_state(restarted, kb)
        return status


async def final_state(client: InProcessClient, kb: str) -> dict[str, Any]:
    handle = base_of(client, kb)
    items = await listing(client, kb)
    return {
        "projection": normalized_projection(handle),
        "items": sorted(
            (i["path"], i["state"], i["from"], i["duplicate"], i["content_id"]) for i in items
        ),
        "scans": len(scan_ids(handle)),
        "work": table_count(handle, "scan_work"),
    }


async def scenario(
    tct_home: Path,
    base: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    crash: tuple[int, str] | None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Scan a tree, change it, scan again; crash in scan ``crash[0]`` at ``crash[1]`` if asked.
    Return the result of the last scan and the final state."""
    build_tree(base, 8)
    client_cm = open_client(tct_home)
    client = await client_cm.__aenter__()
    try:
        kb = await start(client, base)
        install(monkeypatch, **BATCHES)
        if crash is not None and crash[0] == 1:
            await crash_and_resume(client, tct_home, base, kb, monkeypatch, crash[1])
            # the first scan is done; carry on with a second one in a restarted engine
            mutate_tree(base)
            async with open_client(tct_home) as again:
                await again.open_kb(base)
                install(monkeypatch, **BATCHES)
                result = await scan_result(again, kb)
                return result, await final_state(again, kb)
        await scan_result(client, kb)
        mutate_tree(base)
        if crash is None:
            result = await scan_result(client, kb)
            return result, await final_state(client, kb)
        status = await crash_and_resume(client, tct_home, base, kb, monkeypatch, crash[1])
        return status["result"], status["_final"]
    finally:
        await client_cm.__aexit__(None, None, None)


@pytest.mark.parametrize("point", POINTS)
async def test_a_crash_in_the_second_scan_resumes_to_the_same_state(
    tct_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, point: str
) -> None:
    result, state = await scenario(tct_home, tmp_path / "crashed", monkeypatch, crash=(2, point))
    clean_result, clean = await scenario(tct_home, tmp_path / "clean", monkeypatch, crash=None)
    assert stable(result) == stable(clean_result)
    assert state["items"] == clean["items"]
    assert state["projection"] == clean["projection"]  # same records, whatever crashed
    assert state["scans"] == clean["scans"] == 2  # exactly one scan event each time
    assert state["work"] == 0
    kinds = [item[1] for item in state["items"]]
    assert kinds.count("moved") == 2  # a moved file stays moved: it was not classified again
    assert kinds.count("new") == 2 and kinds.count("missing") == 1 and kinds.count("modified") == 1
    assert len(kinds) == 10  # no document was created twice


@pytest.mark.parametrize("point", ["fp_batch:1", "classify_done", "commit_batch:1", "commit_done"])
async def test_a_crash_in_the_very_first_scan_resumes_to_the_same_state(
    tct_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, point: str
) -> None:
    result, state = await scenario(tct_home, tmp_path / "crashed", monkeypatch, crash=(1, point))
    clean_result, clean = await scenario(tct_home, tmp_path / "clean", monkeypatch, crash=None)
    assert stable(result) == stable(clean_result)
    assert state["items"] == clean["items"]
    assert state["projection"] == clean["projection"]
    assert state["scans"] == clean["scans"] == 2


async def test_the_hooks_fire_in_order_and_cover_every_boundary(
    tct_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = tmp_path / "base"
    build_tree(base, 8)
    hook, points = recording_hook()
    async with open_client(tct_home) as client:
        kb = await start(client, base)
        install(monkeypatch, hook=hook, **BATCHES)
        await scan_result(client, kb)
    assert points == [
        "walk_done",
        "fp_batch:1",
        "fp_batch:2",
        "classify_done",
        "commit_batch:1",
        "commit_batch:2",
        "commit_batch:3",
        "commit_batch:4",
        "commit_done",
        "catch_up_done",
        "prequal_done",
        "index_done",
        "history_appended",
        "result_checkpointed",
        "scan_work_cleared",
    ]


async def test_a_crash_while_releasing_cloud_files_does_not_release_them_twice(
    tct_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = tmp_path / "base"
    build_tree(base, 4)
    offline = ("docs/file-0.txt", "notes/file-1.txt", "docs/file-2.txt")
    cloud = RecordingCloud()
    async with open_client(tct_home) as client:
        kb = await start(client, base)
        hook = CrashAt("release:docs/file-2.txt")
        install(monkeypatch, hook=hook, cloud=cloud, source=source_factory(offline=offline))
        killed = (await client.call("kb.scan", {"kb": kb}))["job_id"]
        assert client.engine.jobs.join(killed, timeout=30) and hook.fired.is_set()
        assert sorted(p.name for p in cloud.released) == ["file-0.txt", "file-2.txt"]
        await client.aclose()
    async with open_client(tct_home) as restarted:
        await restarted.open_kb(base)
        install(monkeypatch, cloud=cloud, source=source_factory(offline=offline))
        resumed = (await restarted.call("kb.scan", {"kb": kb}))["job_id"]
        assert resumed == killed
        status = await restarted.job_wait(killed, 60)
    assert status["state"] == "succeeded"
    assert sorted(p.name for p in cloud.released) == ["file-0.txt", "file-1.txt", "file-2.txt"]
    assert status["result"]["cloud_downloaded"] == 3 and status["result"]["cloud_released"] == 3


async def test_a_resume_after_the_stored_work_is_gone_starts_over(
    tct_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An interrupted job whose ``scan_work`` was cleared (another scan ran since) must not skip
    its commit: it starts again from the walk."""
    base = tmp_path / "base"
    build_tree(base, 4)
    async with open_client(tct_home) as client:
        kb = await start(client, base)
        hook = CrashAt("commit_done")
        install(monkeypatch, hook=hook, **BATCHES)
        killed = (await client.call("kb.scan", {"kb": kb}))["job_id"]
        assert client.engine.jobs.join(killed, timeout=30)
        handle = base_of(client, kb)
        with handle.state.transaction() as conn:
            conn.execute("DELETE FROM scan_work")  # the work is lost
        await client.aclose()
    async with open_client(tct_home) as restarted:
        await restarted.open_kb(base)
        install(monkeypatch, **BATCHES)
        resumed = (await restarted.call("kb.scan", {"kb": kb}))["job_id"]
        assert resumed == killed
        status = await restarted.job_wait(killed, 60)
        assert status["state"] == "succeeded"
        # the first run had written the records: starting over finds nothing left to change, and
        # the documents still read "new" because it is that very scan that created them
        assert status["result"]["counts"]["new"] == 4
        assert len(await listing(restarted, kb)) == 4
        assert len(scan_ids(base_of(restarted, kb))) == 1


async def test_the_prequalify_hook_runs_after_the_commit_and_its_writes_are_visible(
    tct_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = tmp_path / "base"
    build_tree(base, 4)
    seen: list[dict[str, Any]] = []

    def prequalify(context: PrequalContext) -> PrequalOutcome:
        kb = context.kb
        # records are written, and the projection already knows the documents
        rows = kb.state.query("SELECT doc_id, content_id FROM documents ORDER BY doc_id")
        seen.append({"documents": len(rows), "scan": context.scan_id})
        docs = DocumentRepository(kb.records, clock=context.ctx.now)
        contents = ContentRepository(kb.records, clock=context.ctx.now)
        stamp = Prequal(producer="tct-prequal@1", at="2026-12-05T09:00:00.000Z")
        with context.ctx.write_lock(), kb.records.batch():
            for row in rows[:2]:
                docs.set_prequal(row["doc_id"], stamp)
                contents.set_prequal(row["content_id"], stamp)
        kb.records.sync()
        assert isinstance(context.ctx, JobContext)
        return PrequalOutcome(prequalified=2, embedded_reads=1)

    async with open_client(tct_home) as client:
        kb = await start(client, base)
        install(monkeypatch, prequalify=prequalify)
        result = await scan_result(client, kb)
        assert seen == [{"documents": 4, "scan": result["scan_id"]}]
        assert result["prequalified"] == 2 and result["embedded_reads"] == 1
        levels = sorted(item["level"] for item in await listing(client, kb))
        assert levels == ["L0", "L0", "L1", "L1"]  # the projection caught up with the hook's writes


async def test_a_plain_integer_from_the_prequalify_hook_counts_as_prequalified(
    tct_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = tmp_path / "base"
    build_tree(base, 2)
    async with open_client(tct_home) as client:
        kb = await start(client, base)
        install(monkeypatch, prequalify=lambda context: 5)
        result = await scan_result(client, kb)
        assert result["prequalified"] == 5 and result["embedded_reads"] == 0


async def test_a_crash_after_the_prequalify_hook_does_not_lose_its_counts(
    tct_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = tmp_path / "base"
    build_tree(base, 2)
    async with open_client(tct_home) as client:
        kb = await start(client, base)
        hook = CrashAt("history_appended")
        install(monkeypatch, hook=hook, prequalify=lambda c: PrequalOutcome(3, 4))
        killed = (await client.call("kb.scan", {"kb": kb}))["job_id"]
        assert client.engine.jobs.join(killed, timeout=30) and hook.fired.is_set()
        await client.aclose()
    async with open_client(tct_home) as restarted:
        await restarted.open_kb(base)
        install(monkeypatch)  # a resumed scan past the hook must not call it again
        status = await restarted.job_wait((await restarted.call("kb.scan", {"kb": kb}))["job_id"])
    assert status["result"]["prequalified"] == 3 and status["result"]["embedded_reads"] == 4
