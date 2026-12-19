"""The approval modes: which plans need a person, and who can change the mode (ADR-30)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from telcontar.core.approval import effective_mode, needs_approval
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.home import TctHome
from telcontar.core.plans.model import Mkdir, Move, Plan
from telcontar.core.repository.kbtoml import KbSettings
from telcontar.core.userconfig import UserConfig, update_user_config
from tests.support.plans import apply_plan, make_plan, preview
from tests.support.scan import build_tree, open_client, scan_result, start

BENIGN = [Mkdir(path="New")]
DESTRUCTIVE = [Mkdir(path="New"), Move(path="docs/file-0.txt", dest_dir="New")]


def plan_of(ops: list[Any]) -> Plan:
    return Plan(plan_id="P", title="t", created_at="t", created_by="x", updated_at="t", ops=ops)


def config(mode: str) -> UserConfig:
    return UserConfig.model_validate({"approval": {"mode": mode}})


def kb_asking(mode: str | None) -> Any:
    settings = KbSettings(kb_id="K", name="n", created="c", approval_mode=mode)
    return SimpleNamespace(settings=settings)


@pytest.mark.parametrize(
    ("mode", "benign", "destructive"),
    [
        ("always", True, True),
        ("destructive_only", False, True),
        ("never", False, False),
        ("policy", True, True),  # no conformance given: a person approves
    ],
)
def test_which_plans_need_approval_in_each_mode(mode: str, benign: bool, destructive: bool) -> None:
    effective = effective_mode(config(mode), kb_asking(None))
    assert needs_approval(effective, plan_of(BENIGN)) is benign
    assert needs_approval(effective, plan_of(DESTRUCTIVE)) is destructive


def test_a_missing_setting_means_policy() -> None:
    """ADR-40: with no policy in force, ``policy`` still asks for every plan."""
    assert effective_mode(UserConfig(), kb_asking(None)) == "policy"


@pytest.mark.parametrize(
    ("user", "kb", "expected"),
    [
        ("never", "always", "always"),  # a base can ask for more
        ("never", "destructive_only", "destructive_only"),
        ("destructive_only", "always", "always"),
        ("always", "never", "always"),  # never for less
        ("destructive_only", "never", "destructive_only"),
        ("never", "policy", "policy"),
        ("destructive_only", "policy", "destructive_only"),
        ("always", "policy", "always"),
        ("never", "nonsense", "always"),  # an unknown value fails closed
    ],
)
def test_a_base_can_only_make_approval_stricter(user: str, kb: str, expected: str) -> None:
    assert effective_mode(config(user), kb_asking(kb)) == expected


def test_the_mode_is_read_from_the_config_file_only(
    tct_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from telcontar.core.userconfig import load_user_config

    monkeypatch.setenv("APPROVAL_MODE", "never")
    monkeypatch.setenv("TCT_APPROVAL_MODE", "never")
    assert load_user_config(TctHome(tct_home)).approval.mode == "policy"
    update_user_config(TctHome(tct_home), {"approval": {"mode": "destructive_only"}})
    assert load_user_config(TctHome(tct_home)).approval.mode == "destructive_only"


@pytest.mark.parametrize(
    ("mode", "ops", "needs"),
    [
        ("always", [{"op": "mkdir", "path": "New"}], True),
        ("destructive_only", [{"op": "mkdir", "path": "New"}], False),
        ("destructive_only", [{"op": "move", "path": "docs/file-0.txt", "dest_dir": "N"}], True),
        ("never", [{"op": "move", "path": "docs/file-0.txt", "dest_dir": "N"}], False),
    ],
)
async def test_the_gate_follows_the_mode_end_to_end(
    tct_home: Path, tmp_path: Path, mode: str, ops: list[dict[str, Any]], needs: bool
) -> None:
    update_user_config(TctHome(tct_home), {"approval": {"mode": mode}})
    async with open_client(tct_home) as client:
        base = tmp_path / "base"
        build_tree(base, 4)
        kb = await start(client, base)
        await scan_result(client, kb)
        plan_id = await make_plan(client, kb, ops)
        shown = await preview(client, kb, plan_id)
        assert shown["approval"] == {"mode": mode, "required": needs, "decided": False}
        token = shown["confirm_token"]
        if needs:
            with pytest.raises(TctError) as caught:
                await client.call(
                    "plan.apply", {"kb": kb, "plan_id": plan_id, "confirm_token": token}
                )
            assert caught.value.code == ErrorCode.approval_required
            assert caught.value.data["mode"] == mode
        else:
            job = await apply_plan(client, kb, plan_id, token)
            assert job["result"]["state"] == "applied"
            log = (await client.call("kb.log", {"kb": kb}))["events"]
            assert next(e for e in log if e["kind"] == "plan.approved")["data"]["by"] == (
                f"mode:{mode}"
            )


async def test_a_plan_with_errors_cannot_be_approved(tct_home: Path, tmp_path: Path) -> None:
    async with open_client(tct_home) as client:
        base = tmp_path / "base"
        build_tree(base, 4)
        kb = await start(client, base)
        await scan_result(client, kb)
        plan_id = await make_plan(
            client, kb, [{"op": "move", "path": "docs/nope.txt", "dest_dir": "N"}]
        )
        shown = await preview(client, kb, plan_id)
        assert not shown["ok"]
        with pytest.raises(TctError) as caught:
            await client.call(
                "plan.approve",
                {"kb": kb, "plan_id": plan_id, "confirm_token": shown["confirm_token"]},
            )
        assert caught.value.data["reason"] == "has_errors"
