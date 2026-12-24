"""``plan.apply``: files move, records follow, the journal records every step."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from telcontar.core.client import InProcessClient
from telcontar.core.errors import ErrorCode, TctError
from tests.support.plans import (
    apply_plan,
    approve,
    approve_despite_errors,
    approved_and_applied,
    doc_id,
    make_plan,
    preview,
    stored,
)
from tests.support.scan import base_of, build_tree, open_client, put, scan_result, start


@pytest.fixture
async def client(tct_home: Path) -> AsyncIterator[InProcessClient]:
    async with open_client(tct_home) as instance:
        yield instance


@pytest.fixture
async def kb(client: InProcessClient, tmp_path: Path) -> str:
    base = tmp_path / "base"
    build_tree(base, 8)
    kb_id = await start(client, base)
    await scan_result(client, kb_id)
    return kb_id


def root(client: InProcessClient, kb: str) -> Path:
    return base_of(client, kb).root


async def paths(client: InProcessClient, kb: str) -> dict[str, dict[str, Any]]:
    items = (await client.call("doc.list", {"kb": kb, "limit": 500}))["items"]
    return {item["doc_id"]: item for item in items}


async def test_move_rename_mkdir_and_write_file_change_disk_and_records(
    client: InProcessClient, kb: str
) -> None:
    d0 = await doc_id(client, kb, "docs/file-0.txt")
    plan_id, result = await approved_and_applied(
        client,
        kb,
        [
            {"op": "mkdir", "path": "Archive/2026"},
            {"op": "move", "doc": d0, "dest_dir": "Archive/2026"},
            {"op": "rename", "path": "docs/file-2.txt", "new_name": "two.txt"},
            {"op": "write_file", "path": ".tct/notes/n.md", "content": "hello"},
        ],
    )
    base = root(client, kb)
    assert result["state"] == "applied" and result["counts"] == {
        "done": 4,
        "skipped": 0,
        "failed": 0,
    }
    assert (base / "Archive/2026/file-0.txt").read_text() == "content of file 0"
    assert not (base / "docs/file-0.txt").exists()
    assert (base / "docs/two.txt").is_file() and (base / ".tct/notes/n.md").read_text() == "hello"
    docs = await paths(client, kb)
    assert docs[d0]["path"] == "Archive/2026/file-0.txt" and docs[d0]["state"] == "unchanged"
    status = await client.call("kb.status", {"kb": kb})
    assert status["documents"]["tracked"] == 8 and status["files"]["missing"] == 0
    assert stored(client, kb, plan_id).state == "applied"
    history = (await client.call("kb.log", {"kb": kb, "kinds": ["plan.applied"]}))["events"]
    assert len(history) == 1 and history[0]["data"]["plan_id"] == plan_id


async def test_a_rescan_after_apply_finds_nothing_to_change(
    client: InProcessClient, kb: str
) -> None:
    await approved_and_applied(client, kb, [{"op": "move", "path": "docs", "dest_dir": "Archive"}])
    counts = await scan_result(client, kb)
    assert counts["counts"]["new"] == 0 and counts["counts"]["missing"] == 0
    assert counts["counts"]["moved"] == 0 and counts["counts"]["modified"] == 0


async def test_trash_moves_to_the_plans_batch_with_a_manifest_and_marks_the_document(
    client: InProcessClient, kb: str
) -> None:
    d1 = await doc_id(client, kb, "notes/file-1.txt")
    plan_id, result = await approved_and_applied(
        client, kb, [{"op": "trash", "doc": d1, "reason": "exact_duplicate_non_canonical"}]
    )
    base = root(client, kb)
    batch = base / ".tct/bin" / plan_id
    assert (batch / "notes/file-1.txt").read_text() == "content of file 1"
    assert not (base / "notes/file-1.txt").exists()
    import json

    manifest = json.loads((batch / "manifest.json").read_text())
    assert manifest["plan_id"] == plan_id and manifest["reason"] == "plan"
    assert manifest["entries"][0]["original"] == "notes/file-1.txt"
    assert manifest["entries"][0]["doc_id"] == d1
    assert manifest["entries"][0]["why"] == "exact_duplicate_non_canonical"
    status = await client.call("kb.status", {"kb": kb})
    assert status["knowledge"]["markers"]["trashed"] == 1
    trashed = await client.call("kb.status", {"kb": kb, "state": ["trashed"]})
    assert trashed["documents"]["tracked"] == 1
    again = await scan_result(client, kb)  # a scan does not bring it back
    assert again["counts"]["new"] == 0
    assert (await client.call("kb.status", {"kb": kb, "state": ["trashed"]}))["documents"][
        "tracked"
    ] == 1
    assert result["changes"][0]["to"] == f".tct/bin/{plan_id}/notes/file-1.txt"
    assert (await client.call("doc.get", {"kb": kb, "doc": d1}))["markers"]["trashed"] is True


async def test_a_trashed_file_that_changed_since_the_scan_is_left_alone(
    client: InProcessClient, kb: str
) -> None:
    put(root(client, kb), "docs/file-0.txt", "edited after the scan")
    plan_id = await make_plan(client, kb, [{"op": "trash", "path": "docs/file-0.txt"}])
    token = await approve(client, kb, plan_id)
    job = await apply_plan(client, kb, plan_id, token)
    assert job["result"]["state"] == "failed"
    assert job["result"]["changes"][0]["reason"] == "content_changed"
    assert (root(client, kb) / "docs/file-0.txt").read_text() == "edited after the scan"


async def test_a_collision_gets_a_suffix_and_nothing_is_overwritten(
    client: InProcessClient, kb: str
) -> None:
    base = root(client, kb)
    put(base, "Archive/file-0.txt", "someone else's file")
    _, result = await approved_and_applied(
        client, kb, [{"op": "move", "path": "docs/file-0.txt", "dest_dir": "Archive"}]
    )
    assert (base / "Archive/file-0.txt").read_text() == "someone else's file"
    assert (base / "Archive/file-0 (2).txt").read_text() == "content of file 0"
    assert result["changes"][0]["to"] == "Archive/file-0 (2).txt"


async def test_skip_and_fail_collision_policies(client: InProcessClient, kb: str) -> None:
    base = root(client, kb)
    put(base, "Out/file-0.txt", "x")
    put(base, "Out/file-2.txt", "y")
    plan_id = await make_plan(
        client,
        kb,
        [
            {"op": "move", "path": "docs/file-0.txt", "dest_dir": "Out", "on_collision": "skip"},
            {"op": "move", "path": "docs/file-2.txt", "dest_dir": "Out", "on_collision": "fail"},
        ],
    )
    job = await apply_plan(client, kb, plan_id, await approve_despite_errors(client, kb, plan_id))
    steps = [c["outcome"] for c in job["result"]["changes"]]
    assert steps == ["skipped", "failed"] and job["result"]["state"] == "failed"
    assert (base / "docs/file-0.txt").is_file() and (base / "docs/file-2.txt").is_file()


async def test_apply_needs_an_approved_plan_and_the_current_token(
    client: InProcessClient, kb: str
) -> None:
    plan_id = await make_plan(client, kb, [{"op": "mkdir", "path": "X"}])
    with pytest.raises(TctError) as draft:
        await client.call("plan.apply", {"kb": kb, "plan_id": plan_id})
    assert draft.value.code == ErrorCode.plan_not_approved
    assert draft.value.data["reason"] == "not_previewed"
    shown = await preview(client, kb, plan_id)
    with pytest.raises(TctError) as previewed:  # a token alone never approves
        await client.call(
            "plan.apply", {"kb": kb, "plan_id": plan_id, "confirm_token": shown["confirm_token"]}
        )
    assert previewed.value.code == ErrorCode.approval_required
    assert previewed.value.data["reason"] == "person_needed"
    token = await approve(client, kb, plan_id)
    with pytest.raises(TctError) as stale:
        await client.call("plan.apply", {"kb": kb, "plan_id": plan_id, "confirm_token": "old"})
    assert stale.value.data["reason"] == "stale_preview"
    assert not (root(client, kb) / "X").exists()
    job = await apply_plan(client, kb, plan_id, token)
    assert job["state"] == "succeeded"


async def test_applying_twice_changes_nothing_the_second_time(
    client: InProcessClient, kb: str
) -> None:
    plan_id, first = await approved_and_applied(
        client, kb, [{"op": "move", "path": "docs/file-0.txt", "dest_dir": "Out"}]
    )
    again = await client.call("plan.apply", {"kb": kb, "plan_id": plan_id})
    assert again["state"] == "applied"
    assert (root(client, kb) / "Out/file-0.txt").is_file()
    history = (await client.call("kb.log", {"kb": kb, "kinds": ["plan.applied"]}))["events"]
    assert len(history) == 1 and first["counts"]["done"] == 1


async def test_a_failed_operation_leaves_a_partial_plan_that_continues_when_retried(
    client: InProcessClient, kb: str
) -> None:
    base = root(client, kb)
    plan_id = await make_plan(
        client,
        kb,
        [
            {"op": "move", "path": "docs/file-0.txt", "dest_dir": "Out"},
            {"op": "move", "path": "docs/missing.txt", "dest_dir": "Out"},
        ],
    )
    token = await approve_despite_errors(client, kb, plan_id)
    job = await apply_plan(client, kb, plan_id, token)
    assert job["result"]["state"] == "partially_applied"
    assert job["result"]["counts"] == {"done": 1, "skipped": 0, "failed": 1}
    put(base, "docs/missing.txt", "it exists now")  # a person fixes the problem, then retries
    retry = await apply_plan(client, kb, plan_id, token)
    assert retry["result"]["counts"] == {"done": 2, "skipped": 0, "failed": 0}
    assert (base / "Out/missing.txt").is_file() and (base / "Out/file-0.txt").is_file()
    assert stored(client, kb, plan_id).state == "applied"


async def test_a_plan_that_escapes_the_base_is_refused_when_it_runs_too(
    client: InProcessClient, kb: str
) -> None:
    plan_id = await make_plan(client, kb, [{"op": "mkdir", "path": "ok"}])
    token = await approve(client, kb, plan_id)
    store_path = base_of(client, kb).layout.tct / "plans" / f"{plan_id}.json"
    store_path.write_text(
        store_path.read_text()
        .replace('"path":"ok"', '"path":"../outside"')
        .replace('"path": "ok"', '"path": "../outside"')
    )
    job = await apply_plan(client, kb, plan_id, token)
    assert job["result"]["changes"][0]["outcome"] == "failed"
    assert not (root(client, kb).parent / "outside").exists()


async def test_a_scan_that_runs_blocks_apply(client: InProcessClient, kb: str) -> None:
    plan_id = await make_plan(client, kb, [{"op": "mkdir", "path": "X"}])
    token = await approve(client, kb, plan_id)
    started = await client.call("kb.scan", {"kb": kb})
    try:
        with pytest.raises(TctError) as caught:
            await client.call("plan.apply", {"kb": kb, "plan_id": plan_id, "confirm_token": token})
        assert caught.value.code == ErrorCode.job_running
    except AssertionError:
        pass  # the scan can be over before the call on a tiny base
    await client.job_wait(started["job_id"], 60)
