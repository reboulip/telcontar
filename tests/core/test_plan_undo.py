"""Undo, trash recovery, crash resume, and the apply + undo round trip."""

from __future__ import annotations

import hashlib
import json
import os
import random
from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

from telcontar.core.client import InProcessClient
from telcontar.core.commands import plan_apply as plan_apply_module
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.plans.apply import apply_handler
from tests.support.plans import (
    apply_plan,
    approve,
    approved_and_applied,
    doc_id,
    make_plan,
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


def snapshot(base: Path) -> dict[str, str]:
    """Every file outside ``.tct`` as ``{path: sha256}``."""
    found = {}
    for folder, dirs, files in os.walk(base):
        dirs[:] = [d for d in dirs if d != ".tct"]
        for name in files:
            path = Path(folder) / name
            found[path.relative_to(base).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    return found


def folders(base: Path) -> set[str]:
    return {
        (Path(f) / d).relative_to(base).as_posix()
        for f, ds, _ in os.walk(base)
        for d in ds
        if ".tct" not in (Path(f) / d).relative_to(base).parts
    }


async def test_undo_puts_everything_back_byte_for_byte(client: InProcessClient, kb: str) -> None:
    base = root(client, kb)
    before, before_dirs = snapshot(base), folders(base)
    d0 = await doc_id(client, kb, "docs/file-0.txt")
    d1 = await doc_id(client, kb, "notes/file-1.txt")
    plan_id, _ = await approved_and_applied(
        client,
        kb,
        [
            {"op": "mkdir", "path": "New/Deep"},
            {"op": "move", "doc": d0, "dest_dir": "New/Deep"},
            {"op": "rename", "path": "docs/file-2.txt", "new_name": "two.txt"},
            {"op": "trash", "doc": d1},
            {"op": "write_file", "path": ".tct/notes/n.md", "content": "hello"},
        ],
    )
    assert snapshot(base) != before
    undone = await client.call("plan.undo", {"kb": kb})  # the last applied plan
    assert undone["plan_id"] == plan_id and undone["state"] == "undone"
    assert snapshot(base) == before
    assert folders(base) == before_dirs  # the folders the plan made are set aside too
    assert not (base / ".tct/notes/n.md").exists()
    docs = (await client.call("doc.list", {"kb": kb, "limit": 100}))["items"]
    assert {d["doc_id"]: d["path"] for d in docs}[d0] == "docs/file-0.txt"
    status = await client.call("kb.status", {"kb": kb})
    assert status["knowledge"]["markers"]["trashed"] == 0 and status["files"]["missing"] == 0
    counts = (await scan_result(client, kb))["counts"]
    assert counts["new"] == counts["missing"] == counts["modified"] == 0
    assert stored(client, kb, plan_id).state == "undone"
    kinds = [e["kind"] for e in (await client.call("kb.log", {"kb": kb}))["events"]]
    assert "plan.undone" in kinds
    with pytest.raises(TctError):  # an undone plan cannot be undone again
        await client.call("plan.undo", {"kb": kb, "plan_id": plan_id})


async def test_undo_never_overwrites_a_file_that_took_the_old_place(
    client: InProcessClient, kb: str
) -> None:
    base = root(client, kb)
    plan_id, _ = await approved_and_applied(
        client, kb, [{"op": "move", "path": "docs/file-0.txt", "dest_dir": "Out"}]
    )
    put(base, "docs/file-0.txt", "a new file took the place")
    await client.call("plan.undo", {"kb": kb, "plan_id": plan_id})
    assert (base / "docs/file-0.txt").read_text() == "a new file took the place"
    assert (base / "docs/file-0 (2).txt").read_text() == "content of file 0"


async def test_undo_leaves_a_file_the_plan_wrote_if_someone_edited_it(
    client: InProcessClient, kb: str
) -> None:
    base = root(client, kb)
    plan_id, _ = await approved_and_applied(
        client, kb, [{"op": "write_file", "path": ".tct/notes/n.md", "content": "v1"}]
    )
    (base / ".tct/notes/n.md").write_text("edited by a person")
    result = await client.call("plan.undo", {"kb": kb, "plan_id": plan_id})
    assert result["counts"] == {"reverted": 0, "kept": 1}
    assert (base / ".tct/notes/n.md").read_text() == "edited by a person"


async def test_only_a_person_may_undo_restore_or_purge(client: InProcessClient, kb: str) -> None:
    plan_id, _ = await approved_and_applied(client, kb, [{"op": "mkdir", "path": "X"}])
    for method, params in (
        ("plan.undo", {"plan_id": plan_id}),
        ("trash.restore", {"batch": "b"}),
        ("trash.purge", {"batches": ["b"]}),
    ):
        with pytest.raises(TctError) as caught:
            await client.engine.call(method, {"kb": kb, **params}, actor="mcp:test")
        assert caught.value.code == ErrorCode.approval_required, method
    assert (root(client, kb) / "X").is_dir()


async def test_restore_and_purge_work_on_a_trash_batch(client: InProcessClient, kb: str) -> None:
    base = root(client, kb)
    d1 = await doc_id(client, kb, "notes/file-1.txt")
    plan_id, _ = await approved_and_applied(client, kb, [{"op": "trash", "doc": d1}])
    listed = (await client.call("trash.list", {"kb": kb}))["batches"]
    assert [b["batch"] for b in listed] == [plan_id] and listed[0]["entries"] == 1
    put(base, "notes/file-1.txt", "someone else's")
    restored = await client.call("trash.restore", {"kb": kb, "batch": plan_id})
    assert restored["restored"] == [{"original": "notes/file-1.txt", "to": "notes/file-1 (2).txt"}]
    assert (base / "notes/file-1.txt").read_text() == "someone else's"
    assert (base / "notes/file-1 (2).txt").read_text() == "content of file 1"
    status = await client.call("kb.status", {"kb": kb})
    assert status["knowledge"]["markers"]["trashed"] == 0
    doc = await client.call("doc.get", {"kb": kb, "doc": d1})
    assert doc["path"] == "notes/file-1 (2).txt"
    purged = await client.call("trash.purge", {"kb": kb, "batches": [plan_id]})
    assert purged["purged"] == [plan_id]
    assert not (base / ".tct/bin" / plan_id).exists()
    assert (await client.call("trash.list", {"kb": kb}))["batches"] == []
    with pytest.raises(TctError):
        await client.call("trash.purge", {"kb": kb, "batches": ["../.."]})
    with pytest.raises(TctError):
        await client.call("trash.purge", {"kb": kb, "batches": ["nope"]})


async def test_trash_list_can_filter_by_age(client: InProcessClient, kb: str) -> None:
    d1 = await doc_id(client, kb, "notes/file-1.txt")
    await approved_and_applied(client, kb, [{"op": "trash", "doc": d1}])
    assert (await client.call("trash.list", {"kb": kb, "older_than_days": 1}))["batches"] == []
    assert len((await client.call("trash.list", {"kb": kb, "older_than_days": 0}))["batches"]) == 1


# -- a crash in the middle -------------------------------------------------------------------


@contextmanager
def crash_at(point: str) -> Iterator[None]:
    def hook(name: str) -> None:
        if name == point:
            raise RuntimeError(f"simulated crash at {point}")

    previous = plan_apply_module.HANDLER_FACTORY
    plan_apply_module.HANDLER_FACTORY = lambda engine: apply_handler(engine.resolve_kb, hook)
    try:
        yield
    finally:
        plan_apply_module.HANDLER_FACTORY = previous


@pytest.mark.parametrize("point", ["begin:1", "act:1", "done:1"])
async def test_a_crash_in_the_middle_resumes_to_the_same_end(
    client: InProcessClient, kb: str, point: str
) -> None:
    base = root(client, kb)
    d1 = await doc_id(client, kb, "notes/file-1.txt")
    ops = [
        {"op": "move", "path": "docs/file-0.txt", "dest_dir": "Out"},
        {"op": "trash", "doc": d1},
        {"op": "rename", "path": "docs/file-2.txt", "new_name": "two.txt"},
    ]
    plan_id = await make_plan(client, kb, ops)
    token = await approve(client, kb, plan_id)
    with crash_at(point):
        crashed = await apply_plan(client, kb, plan_id, token)
    assert crashed["state"] == "failed"
    assert stored(client, kb, plan_id).state == "applying"
    again = await apply_plan(client, kb, plan_id, token)
    assert again["state"] == "succeeded", again
    assert again["result"]["state"] == "applied"
    assert again["result"]["counts"]["failed"] == 0
    assert (base / "Out/file-0.txt").is_file() and (base / "docs/two.txt").is_file()
    assert (base / ".tct/bin" / plan_id / "notes/file-1.txt").is_file()
    assert not (base / "notes/file-1.txt").exists()
    status = await client.call("kb.status", {"kb": kb})
    assert status["knowledge"]["markers"]["trashed"] == 1
    counts = (await scan_result(client, kb))["counts"]
    assert counts["new"] == 0 and counts["modified"] == 0
    docs = (await client.call("doc.list", {"kb": kb, "limit": 100}))["items"]
    paths = {d["path"] for d in docs if d["state"] != "trashed"}
    assert {"Out/file-0.txt", "docs/two.txt"} <= paths
    await client.call("plan.undo", {"kb": kb, "plan_id": plan_id})  # and it still undoes


# -- the property -----------------------------------------------------------------------------


@pytest.mark.parametrize("seed", range(6))
async def test_apply_then_undo_is_the_identity_on_random_plans(
    client: InProcessClient, kb: str, seed: int
) -> None:
    rng = random.Random(seed)
    base = root(client, kb)
    before, before_dirs = snapshot(base), folders(base)
    names = sorted(before)
    ops: list[dict[str, Any]] = []
    for path in rng.sample(names, k=5):
        kind = rng.choice(["move", "rename", "trash", "move_new"])
        if kind == "move":
            ops.append({"op": "move", "path": path, "dest_dir": rng.choice(["docs", "Out", "a/b"])})
        elif kind == "move_new":
            ops.append({"op": "move", "path": path, "dest_dir": f"Fresh{seed}/{rng.randint(0, 2)}"})
        elif kind == "rename":
            ops.append({"op": "rename", "path": path, "new_name": f"r{rng.randint(0, 3)}.txt"})
        else:
            ops.append({"op": "trash", "path": path})
    plan_id = await make_plan(client, kb, ops)
    token = await approve(client, kb, plan_id)
    job = await apply_plan(client, kb, plan_id, token)
    assert job["state"] == "succeeded", job
    assert job["result"]["counts"]["failed"] == 0 and job["result"]["counts"]["done"] >= 1, job
    assert snapshot(base) != before
    await client.call("plan.undo", {"kb": kb, "plan_id": plan_id})
    assert snapshot(base) == before
    assert folders(base) == before_dirs
    counts = (await scan_result(client, kb))["counts"]
    assert counts["new"] == counts["missing"] == counts["modified"] == 0


async def test_the_journal_is_one_json_line_per_step(client: InProcessClient, kb: str) -> None:
    plan_id, _ = await approved_and_applied(client, kb, [{"op": "mkdir", "path": "J"}])
    journal = base_of(client, kb).layout.journal / "undo" / f"{plan_id}.jsonl"
    steps = [json.loads(line)["step"] for line in journal.read_text().splitlines()]
    assert steps == ["begin", "done"]
