"""``setup.*`` (AL5b): the wizard of the app runs the steps of ``tct setup``: the plan first, then
the changes of that plan only, for the user only; the key never lands in a stored job. Everything
happens in a fake home."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from telcontar.agent import providers
from telcontar.core.client import InProcessClient
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.home import TctHome
from telcontar.core.safety.keystore import KeyStore
from telcontar.core.userconfig import load_user_config
from telcontar.install.manage import read_manifest
from telcontar.install.setup import STEPS
from tests.support.fake_llm import FakeLLM
from tests.support.keyring import InMemoryKeyring
from tests.support.scan import build_tree, open_client

KEY = "sk-test-not-a-real-key"


@pytest.fixture
def fake_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    fake = tmp_path / "fakehome"
    (fake / ".claude").mkdir(parents=True)  # Claude Code is found
    for name in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(name, str(fake))
    monkeypatch.setenv("APPDATA", str(fake / "AppData"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(fake / ".config"))
    return fake


@pytest.fixture
def keys(monkeypatch: pytest.MonkeyPatch) -> KeyStore:
    store = KeyStore(InMemoryKeyring())
    monkeypatch.setattr(providers, "make_keystore", lambda: store)
    return store


@pytest.fixture
async def client(tct_home: Path, fake_home: Path) -> AsyncIterator[InProcessClient]:
    async with open_client(tct_home) as instance:
        yield instance


def answers(base: Path) -> dict[str, Any]:
    return {
        "language": "fr",
        "runtimes": ["claude-code"],
        "provider": {"id": "mine", "base_url": "https://llm.example/v1", "model": "m-1"},
        "base": str(base),
        "profile": "generic",
        "check": False,
    }


async def test_the_app_wizard_applies_the_plan_it_showed_and_keeps_the_key_out_of_jobs(
    client: InProcessClient, keys: KeyStore, tct_home: Path, fake_home: Path, tmp_path: Path
) -> None:
    facts = await client.call("setup.facts")
    assert facts["language"] is None and "generic" in facts["profiles"]
    assert {"id": "claude-code", "label": "Claude Code", "detected": True, "connected": False} in (
        facts["runtimes"]
    )
    base = tmp_path / "docs"
    build_tree(base)
    assert facts["explorer"] is False  # a registry, and no menu yet
    wire = {"answers": {**answers(base), "explorer": True}, "key": KEY}

    plan = await client.call("setup.plan", wire)
    changes = [c for step in plan["steps"] for c in step["changes"]]
    assert any("language = fr" in c for c in changes)
    assert any("store the key of provider mine" in c for c in changes)
    assert any(c.startswith("create a base in") for c in changes)
    assert sum("right-click" in c for c in changes) == 1  # one line, not one for each key
    assert load_user_config(TctHome(tct_home)).language is None  # a plan changes nothing
    assert keys.get("mine") is None and not (base / ".tct").exists()

    stale = {**wire, "answers": {**wire["answers"], "language": "de"}, "digest": plan["digest"]}
    with pytest.raises(TctError) as caught:
        await client.call("setup.apply", stale)
    assert caught.value.data["reason"] == "stale_digest"
    with pytest.raises(TctError) as caught:
        await client.engine.call(
            "setup.apply", {**wire, "digest": plan["digest"]}, actor="mcp:model"
        )
    assert caught.value.code == ErrorCode.approval_required

    started = await client.call("setup.apply", {**wire, "digest": plan["digest"]})
    done = await client.job_wait(started["job_id"], 60)
    assert done["state"] == "succeeded", done
    assert done["progress"] == {"done": len(STEPS) - 1, "total": len(STEPS)}  # it was at the check
    names = [step["name"] for step in done["result"]["steps"]]
    assert names[-1] == "check" and "base" in names
    assert done["result"]["kb_id"] == (await client.open_kb(str(base)))["kb_id"]
    assert load_user_config(TctHome(tct_home)).language == "fr"
    assert keys.get("mine") == KEY and (base / ".tct").is_dir()
    assert (fake_home / ".claude.json").is_file()  # Claude Code is connected
    record = read_manifest(TctHome(tct_home))["setup"]
    assert record["keyring"] == ["mine"] and record["bases"] == [str(base.resolve())]
    for path in [*tct_home.rglob("*"), *base.joinpath(".tct").rglob("*")]:
        # The open base holds writer.lock: Windows refuses to read it, and nothing is written in it.
        if path.is_file() and path.name != "writer.lock":
            assert KEY.encode() not in path.read_bytes(), path  # not in a job, not in a log

    assert (await client.call("setup.facts"))["explorer"] is True
    again = await client.call("setup.plan", wire)
    assert [c for step in again["steps"] for c in step["changes"]] == []  # nothing left to do


async def test_a_provider_is_checked_before_it_is_saved(
    client: InProcessClient, keys: KeyStore, tct_home: Path
) -> None:
    with FakeLLM(key=KEY) as fake:
        typed = {"id": "mine", "base_url": fake.url, "model": "m-1"}
        found = await client.call("setup.check", {"provider": typed, "key": KEY})
        assert (found["provider"], found["model"]) == ("mine", "m-1")
        assert keys.get("mine") is None and not load_user_config(TctHome(tct_home)).providers
        for more, reason in (({}, "no_key"), ({"key": "wrong"}, "bad_key")):
            with pytest.raises(TctError) as caught:
                await client.call("setup.check", {"provider": typed, **more})
            assert caught.value.data["reason"] == reason
        keys.set("mine", KEY)
        await client.call("setup.check", {"provider": typed})  # the stored key
        with pytest.raises(TctError) as caught:
            await client.engine.call("setup.check", {"provider": typed}, actor="mcp:model")
        assert caught.value.code == ErrorCode.approval_required
