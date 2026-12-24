"""A base whose folder refuses writes (Windows' controlled folder access, a lost permission) says
``write_refused``, wherever the write comes from: a command, a job, one operation of a plan."""

from __future__ import annotations

import os
import sys
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import pytest

from telcontar.core.client import InProcessClient
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.repository import base as base_module
from telcontar.core.repository.base import refusal
from tests.support.plans import apply_plan, approve, make_plan
from tests.support.scan import base_of, build_tree, open_client, put, scan_result, start

needs_modes = pytest.mark.skipif(
    sys.platform == "win32" or os.geteuid() == 0, reason="needs folder modes that bind the user"
)


@pytest.fixture
async def client(tct_home: Path) -> AsyncIterator[InProcessClient]:
    async with open_client(tct_home) as instance:
        yield instance


@pytest.fixture
async def kb(client: InProcessClient, tmp_path: Path) -> str:
    build_tree(tmp_path / "base", 4)
    kb_id = await start(client, tmp_path / "base")
    await scan_result(client, kb_id)
    return kb_id


@pytest.fixture
def closed() -> Iterator[list[Path]]:
    """Folders a test closed to writes: open again at the end, so that pytest can remove them."""
    folders: list[Path] = []
    yield folders
    for folder in folders:
        folder.chmod(0o700)


def close(folder: Path, closed: list[Path]) -> None:
    for each in [folder, *(p for p in folder.rglob("*") if p.is_dir())]:
        closed.append(each)
        each.chmod(0o500)


@needs_modes
async def test_a_command_and_a_scan_name_the_refusal(
    client: InProcessClient, kb: str, closed: list[Path]
) -> None:
    root = base_of(client, kb).root
    put(root, "docs/new.txt", "a new file to record")
    close(root, closed)
    with pytest.raises(TctError) as caught:
        await client.call("note.save", {"kb": kb, "kind": "memory", "text": "x"})
    assert caught.value.code == ErrorCode.write_refused
    assert caught.value.data == {"path": str(root), "can_allow": False}
    started = await client.call("kb.scan", {"kb": kb})
    job = await client.job_wait(started["job_id"])
    assert job["state"] == "failed" and job["error"]["code"] == "write_refused", job
    assert job["error"]["data"]["path"] == str(root)


@needs_modes
async def test_an_operation_in_a_closed_folder_says_so_and_the_others_go_on(
    client: InProcessClient, kb: str, closed: list[Path]
) -> None:
    root = base_of(client, kb).root
    (root / "shut").mkdir()
    ops = [
        {"op": "move", "path": "docs/file-0.txt", "dest_dir": "shut"},
        {"op": "move", "path": "docs/file-2.txt", "dest_dir": "Archive"},
    ]
    plan_id = await make_plan(client, kb, ops)
    token = await approve(client, kb, plan_id)
    close(root / "shut", closed)
    job = await apply_plan(client, kb, plan_id, token)
    assert job["result"]["counts"] == {"done": 1, "skipped": 0, "failed": 1}, job
    journal = "".join(
        p.read_text("utf-8") for p in root.glob(f".tct/**/*{plan_id}*") if p.is_file()
    )
    assert '"write_refused"' in journal and '"os_error"' not in journal
    assert (root / "docs/file-0.txt").is_file()


def test_only_a_folder_that_refuses_writes_is_a_refusal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / ".tct").mkdir()
    (tmp_path / "docs").mkdir()
    held = PermissionError(13, "held by another program", str(tmp_path / "docs/a.docx"))
    outside = PermissionError(13, "no", str(tmp_path.parent / "config.toml"))
    assert refusal(tmp_path, held) is None  # Office holds the file: its folder takes writes
    monkeypatch.setattr(base_module, "_writable", lambda folder: folder.name != "docs")
    named = refusal(tmp_path, held)
    assert named is not None and named.code == ErrorCode.write_refused
    assert refusal(tmp_path, outside) is None  # not a folder of this base
    gone = FileNotFoundError(2, "gone", str(tmp_path / "old/a.txt"))
    assert refusal(tmp_path, gone) is None and refusal(tmp_path, ValueError("x")) is None


def test_the_probe_leaves_nothing(tmp_path: Path) -> None:
    assert base_module._writable(tmp_path) and not list(tmp_path.iterdir())
