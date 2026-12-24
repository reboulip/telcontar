# ruff: noqa: F811  (the imported fixtures are used by name)
"""Fixes from the ponytail review of Phase 38 (the machine policy): each case failed before."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from telcontar.core import machinepolicy
from telcontar.core.errors import ErrorCode, TctError
from tests.core.test_machine_policy import Write, client, machine_policy, registry  # noqa: F401
from tests.support.scan import start


async def test_a_locked_value_the_app_sends_back_is_not_written_to_the_user_file(
    machine_policy: Write, client: Any
) -> None:
    machine_policy('[egress]\nmode = "local_only"\n[routing]\nclassify = "local"\n')
    await client.call(
        "settings.save",
        {
            "language": "fr",
            "routing": {"classify": "local", "entities": "runtime"},
            "egress": {"mode": "local_only"},
        },
    )
    text = client.engine.home.config_file.read_text(encoding="utf-8")
    assert "entities" in text and "classify" not in text and "local_only" not in text


async def test_a_base_made_before_the_allowlist_does_not_open_when_its_profile_is_outside_it(
    machine_policy: Write, client: Any, tmp_path: Path
) -> None:
    (tmp_path / "old").mkdir()
    await client.call("kb.init", {"path": str(tmp_path / "old"), "profile": "is_it_project"})
    await client.call(
        "kb.close", {"kb": (await client.call("kb.open", {"path": str(tmp_path / "old")}))["kb_id"]}
    )
    machine_policy('[allow]\nprofiles = ["generic"]\n')
    with pytest.raises(TctError) as caught:
        await client.call("kb.open", {"path": str(tmp_path / "old")})
    assert caught.value.code == ErrorCode.policy_locked
    (tmp_path / "ok").mkdir()
    await start(client, tmp_path / "ok")  # generic: allowed


def test_the_change_stamp_follows_the_registry_key_without_reading_its_values(
    registry: Any,
) -> None:
    before = machinepolicy.stamp()
    registry.set("HKLM", machinepolicy.REGISTRY_KEY, "approval.mode", "always")
    assert machinepolicy.stamp() != before
