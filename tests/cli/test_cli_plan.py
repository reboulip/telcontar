"""``tct plan``: a person approves at a terminal, with no flag that skips the question."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from click.testing import Result
from typer.testing import CliRunner

from telcontar.cli.commands import plan as plan_cli
from telcontar.cli.main import app
from tests.support.plans import make_plan
from tests.support.scan import build_tree

runner = CliRunner()


def tct(*args: str, code: int = 0, input: str | None = None) -> Result:
    result = runner.invoke(app, list(args), input=input)
    assert result.exit_code == code, result.output
    return result


def as_json(*args: str, code: int = 0, input: str | None = None) -> Any:
    out = tct(*args, "--json", code=code, input=input).stdout
    return json.loads(out[out.index("{") :])  # the runner echoes the typed answer first


@pytest.fixture
def base(tmp_path: Path) -> Path:
    root = tmp_path / "base"
    build_tree(root, 6)
    tct("init", str(root))
    tct("scan", "--kb", str(root))
    return root


@pytest.fixture
def plan_id(base: Path) -> str:
    from telcontar.cli.app import make_client

    async def go() -> str:
        async with make_client() as client:
            kb = (await client.open_kb(str(base)))["kb_id"]
            return await make_plan(
                client, kb, [{"op": "move", "path": "docs/file-0.txt", "dest_dir": "Archive"}]
            )

    return asyncio.run(go())


def test_approve_refuses_without_a_terminal(base: Path, plan_id: str) -> None:
    out = as_json("plan", "approve", plan_id, "--kb", str(base), code=3)
    assert out["error"]["code"] == "approval_required"
    assert out["error"]["data"]["reason"] == "person_needed"


def test_there_is_no_flag_that_skips_the_question(base: Path, plan_id: str) -> None:
    for flag in ("--yes", "-y", "--force"):
        tct("plan", "approve", plan_id, flag, "--kb", str(base), code=2)


def test_approve_asks_then_apply_moves_the_file(
    base: Path, plan_id: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(plan_cli, "interactive", lambda: True)
    shown = as_json("plan", "preview", plan_id, "--kb", str(base))
    assert shown["approval"]["required"] and shown["state"] == "previewed"
    tct("plan", "apply", plan_id, "--kb", str(base), code=3)  # not approved yet
    declined = tct("plan", "approve", plan_id, "--kb", str(base), code=3, input="n\n")
    assert "not approved" in declined.stderr and (base / "docs/file-0.txt").is_file()
    approved = as_json("plan", "approve", plan_id, "--kb", str(base), input="y\n")
    assert approved["state"] == "approved" and approved["via"] in ("cli", "in-process")
    applied = as_json("plan", "apply", plan_id, "--kb", str(base))
    assert applied["state"] == "applied" and applied["counts"]["done"] == 1
    assert (base / "Archive/file-0.txt").is_file() and not (base / "docs/file-0.txt").exists()
    undone = as_json("undo", "--kb", str(base))
    assert undone["state"] == "undone" and (base / "docs/file-0.txt").is_file()
    again = as_json("plan", "apply", plan_id, "--kb", str(base), code=1)
    assert again["error"]["code"] == "plan_already_applied"
