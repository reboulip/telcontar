"""Fixes found by the Phase 32 review: approval is checked again under the lock, untrusted paths
in manifests are not followed, ``write_file`` outside the notes needs approval, undo walks back."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from telcontar.core.approval import needs_approval
from telcontar.core.client import InProcessClient
from telcontar.core.commands import plan_apply as plan_apply_module
from telcontar.core.errors import TctError
from tests.support.plans import apply_plan, approve, approved_and_applied, make_plan, stored
from tests.support.scan import base_of, build_tree, open_client, scan_result, start


@pytest.fixture
async def client(tct_home: Path) -> AsyncIterator[InProcessClient]:
    async with open_client(tct_home) as instance:
        yield instance


@pytest.fixture
async def kb(client: InProcessClient, tmp_path: Path) -> str:
    base = tmp_path / "base"
    build_tree(base, 6)
    kb_id = await start(client, base)
    await scan_result(client, kb_id)
    return kb_id


def move(path: str, dest: str) -> list[dict]:
    return [{"op": "move", "path": path, "dest_dir": dest}]


async def test_undo_without_an_id_walks_back_one_plan_at_a_time(
    client: InProcessClient, kb: str
) -> None:
    root = base_of(client, kb).root
    await approved_and_applied(client, kb, move("docs/file-0.txt", "A"))
    await approved_and_applied(client, kb, move("docs/file-2.txt", "B"))
    await client.call("plan.undo", {"kb": kb})
    assert (root / "docs/file-2.txt").is_file() and (root / "A/file-0.txt").is_file()
    await client.call("plan.undo", {"kb": kb})
    assert (root / "docs/file-0.txt").is_file()
    with pytest.raises(TctError):
        await client.call("plan.undo", {"kb": kb})


async def test_a_plan_edited_after_approval_is_not_run_by_the_job(
    client: InProcessClient, kb: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = base_of(client, kb).root
    plan_id = await make_plan(client, kb, move("docs/file-0.txt", "A"))
    token = await approve(client, kb, plan_id)
    # an edit between the approval and the job: the plan is a draft again, its approval is gone
    await client.call(
        "plan.add_ops", {"kb": kb, "plan_id": plan_id, "ops": move("docs/file-2.txt", "B")}
    )
    assert stored(client, kb, plan_id).approval is None
    monkeypatch.setattr(
        plan_apply_module, "ensure_approved", lambda *a, **k: False
    )  # skip the gate
    job = await apply_plan(client, kb, plan_id, token)
    assert job["state"] == "failed"
    assert (root / "docs/file-0.txt").is_file() and (root / "docs/file-2.txt").is_file()


async def test_restore_does_not_follow_a_manifest_that_points_outside(
    client: InProcessClient, kb: str, tmp_path: Path
) -> None:
    root = base_of(client, kb).root
    plan_id, _ = await approved_and_applied(
        client, kb, [{"op": "trash", "path": "docs/file-0.txt", "reason": "t"}]
    )
    manifest = root / ".tct/bin" / plan_id / "manifest.json"
    data = json.loads(manifest.read_text(encoding="utf-8"))
    secret = tmp_path / "secret.txt"
    secret.write_text("outside the base", encoding="utf-8")
    data["entries"][0]["stored"] = "../../../../secret.txt"
    manifest.write_text(json.dumps(data), encoding="utf-8")
    result = await client.call("trash.restore", {"kb": kb, "batch": plan_id})
    assert result["restored"] == [] and result["skipped"] == 1
    assert secret.read_text(encoding="utf-8") == "outside the base"


async def test_a_write_outside_the_notes_folder_needs_approval_in_every_safe_mode(
    client: InProcessClient, kb: str
) -> None:
    hook = [{"op": "write_file", "path": ".git/hooks/pre-commit", "content": "#!/bin/sh\n"}]
    note = [{"op": "write_file", "path": ".tct/notes/a.md", "content": "hello"}]
    hook_plan = stored(client, kb, await make_plan(client, kb, hook))
    note_plan = stored(client, kb, await make_plan(client, kb, note))
    assert needs_approval("destructive_only", hook_plan) is True
    assert needs_approval("destructive_only", note_plan) is False
    assert needs_approval("never", hook_plan) is False
