"""``tct undo``, ``tct restore`` and ``tct purge`` from the command line."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from telcontar.cli.main import app
from tests.support.scan import build_tree

runner = CliRunner()


def tct(*args: str, code: int = 0, input: str | None = None) -> Any:
    result = runner.invoke(app, list(args), input=input)
    assert result.exit_code == code, result.output
    return result


def as_json(*args: str, code: int = 0, input: str | None = None) -> Any:
    return json.loads(tct(*args, "--json", code=code, input=input).stdout)


@pytest.fixture
def base(tmp_path: Path) -> Path:
    root = tmp_path / "base"
    build_tree(root, 6)
    tct("init", str(root))
    tct("scan", "--kb", str(root))
    return root


def apply(base: Path, ops: list[dict[str, Any]]) -> str:
    """Make and approve a plan with the core (the approval CLI is AG3), then apply it with the core."""
    import asyncio

    from telcontar.cli.app import make_client
    from tests.support.plans import apply_plan, approve, make_plan

    async def go() -> str:
        async with make_client() as client:
            kb = (await client.open_kb(str(base)))["kb_id"]
            plan = await make_plan(client, kb, ops)
            token = await approve(client, kb, plan)
            job = await apply_plan(client, kb, plan, token)
            assert job["state"] == "succeeded", job
            return plan

    return asyncio.run(go())


def test_undo_restore_and_purge_round_trip(base: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TCT_IN_PROCESS", "1")
    plan_id = apply(base, [{"op": "trash", "path": "notes/file-1.txt"}])
    assert not (base / "notes/file-1.txt").exists()
    listed = as_json("restore", "--list", "--kb", str(base))
    assert [b["batch"] for b in listed["batches"]] == [plan_id]
    restored = as_json("restore", plan_id, "--kb", str(base))
    assert restored["restored"][0]["to"] == "notes/file-1.txt"
    assert (base / "notes/file-1.txt").read_text() == "content of file 1"
    undone = as_json("undo", "--kb", str(base))
    assert undone["state"] == "undone"
    # purge needs a confirmation, or --yes
    tct("purge", plan_id, "--kb", str(base), code=1, input="n\n")
    assert (base / ".tct/bin" / plan_id).is_dir()
    purged = as_json("purge", plan_id, "--yes", "--kb", str(base))
    assert purged["purged"] == [plan_id] and not (base / ".tct/bin" / plan_id).exists()


def test_the_commands_ask_for_what_they_need(base: Path) -> None:
    tct("restore", "--kb", str(base), code=2)
    tct("purge", "--kb", str(base), code=2)
