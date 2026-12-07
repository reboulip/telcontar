"""The 1.x ``_quarantine/`` files go to the trash through an ordinary plan (AG3, ADR-11)."""

from __future__ import annotations

import shutil
from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from telcontar.core.client import InProcessClient
from telcontar.core.errors import ErrorCode, TctError
from tests.core.test_commands_migrate import FIXTURE
from tests.support.plans import apply_plan, approve
from tests.support.repository import tree_snapshot
from tests.support.scan import open_client, scan_result


@pytest.fixture
async def client(tct_home: Path) -> AsyncIterator[InProcessClient]:
    async with open_client(tct_home) as instance:
        yield instance


async def test_the_quarantine_plan_moves_the_files_into_the_fixed_batch_and_undoes(
    client: InProcessClient, tmp_path: Path
) -> None:
    root = tmp_path / "copy of sirh"
    shutil.copytree(FIXTURE, root)
    kb = (await client.call("kb.migrate", {"path": str(root)}))["kb_id"]
    await client.open_kb(root)
    await scan_result(client, kb)
    quarantined = sorted(p for p in (root / "_quarantine").rglob("*") if p.is_file())
    assert quarantined
    before = {r: s for r, s in tree_snapshot(root).items() if not r.startswith(".tct/")}
    plan = await client.call("plan.migrate_quarantine", {"kb": kb})
    assert plan["op_count"] == len(quarantined)
    shown = await client.call("plan.preview", {"kb": kb, "plan_id": plan["plan_id"]})
    assert shown["ok"] and shown["approval"]["required"]
    assert all(c["to"].startswith(".tct/bin/migrated-1x/_quarantine/") for c in shown["changes"])
    with pytest.raises(TctError) as caught:  # a person must approve it
        await client.call(
            "plan.apply",
            {"kb": kb, "plan_id": plan["plan_id"], "confirm_token": shown["confirm_token"]},
        )
    assert caught.value.code == ErrorCode.approval_required
    token = await approve(client, kb, plan["plan_id"])
    job = await apply_plan(client, kb, plan["plan_id"], token)
    assert job["result"]["state"] == "applied", job
    assert not any(p.exists() for p in quarantined)
    thumbs = root / ".tct/bin/migrated-1x/_quarantine/Thumbs.db"
    assert thumbs.is_file()
    batches = (await client.call("trash.list", {"kb": kb}))["batches"]
    assert [b["batch"] for b in batches] == ["migrated-1x"]
    reason = next(
        c["reason"] for c in job["result"]["changes"] if c["from"] == "_quarantine/Thumbs.db"
    )
    assert reason == "1.x quarantine; was: Nouveau dossier/Thumbs.db"
    await client.call("plan.undo", {"kb": kb, "plan_id": plan["plan_id"]})
    assert {r: s for r, s in tree_snapshot(root).items() if not r.startswith(".tct/")} == before


async def test_a_base_without_quarantine_files_has_nothing_to_plan(
    client: InProcessClient, tmp_path: Path
) -> None:
    base = tmp_path / "plain"
    base.mkdir()
    (base / "a.txt").write_text("a")
    kb = (await client.call("kb.init", {"path": str(base)}))["kb_id"]
    await client.open_kb(base)
    with pytest.raises(TctError) as caught:
        await client.call("plan.migrate_quarantine", {"kb": kb})
    assert caught.value.code == ErrorCode.invalid_argument
