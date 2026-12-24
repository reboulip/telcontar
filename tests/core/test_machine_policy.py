"""The machine policy (AM2a, DEP-04, ADR-41): floors, pins and allowlists an administrator imposes.

Every engine here is built through ``open_client`` on real files: ``Engine(config=...)`` would skip
the policy. The ``machine_policy`` fixture writes the machine file and accepts it as an
administrator's; the registry is the fake of ``tests/support/registry.py``.
"""

from __future__ import annotations

import asyncio
import os
import sys
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

import pytest

from telcontar.agent import providers
from telcontar.core import machinepolicy, winregistry
from telcontar.core.client import InProcessClient
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.home import TctHome
from telcontar.core.inference import store
from telcontar.core.inference.manifest import load_manifest
from telcontar.core.userconfig import UserConfig, load_user_config, update_user_config
from telcontar.install.setup import Answers, Setup, run
from telcontar.install.runtimes import InstallEnv
from tests.core.test_safety_egress import build, refused
from tests.support.scan import open_client, start

Write = Callable[[str], Path]


@pytest.fixture
def machine_policy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Write:
    """Write the machine file and accept it as an administrator's."""
    path = tmp_path / "machine" / "policy.toml"
    monkeypatch.setattr(machinepolicy, "policy_file", lambda: path)
    monkeypatch.setattr(machinepolicy, "untrusted", lambda found: None)

    def write(text: str) -> Path:
        path.parent.mkdir(exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    return write


@pytest.fixture
def registry() -> Any:
    found = winregistry.make_registry()
    assert found is not None
    return found


@pytest.fixture
async def client(tct_home: Path) -> AsyncIterator[InProcessClient]:
    async with open_client(tct_home) as instance:
        yield instance


def effective(tct_home: Path, user: dict[str, Any] | None = None) -> UserConfig:
    if user:
        update_user_config(TctHome(tct_home), user)
    return load_user_config(TctHome(tct_home))


def locked(error: pytest.ExceptionInfo[TctError], setting: str) -> dict[str, Any]:
    assert error.value.code == ErrorCode.policy_locked, error.value.message
    assert error.value.data and error.value.data["setting"] == setting
    return error.value.data


# -- floors, pins, allowlists ---------------------------------------------------------------------


def test_floors_win_and_a_user_may_still_be_stricter(machine_policy: Write, tct_home: Path) -> None:
    machine_policy(
        'schema = 1\n[approval]\nmode = "destructive_only"\n[egress]\nmode = "local_only"\n'
    )
    config = effective(tct_home, {"approval": {"mode": "never"}, "egress": {"mode": "allowed"}})
    assert (config.approval.mode, config.egress.mode) == ("destructive_only", "local_only")
    assert effective(tct_home, {"approval": {"mode": "always"}}).approval.mode == "always"
    assert TctHome(tct_home).config_file.read_text(encoding="utf-8").count("never") == 0
    assert 'mode = "allowed"' in TctHome(tct_home).config_file.read_text(encoding="utf-8")


def test_pins_replace_the_user_values_and_no_local_inference_beats_a_routing_pin(
    machine_policy: Write, tct_home: Path
) -> None:
    path = machine_policy(
        '[egress]\nlocal_runtimes = ["mcp:ollama"]\n[routing]\nclassify = "local"\n'
        '[models]\nmirror = "https://models.example.org"\n'
    )
    user = {"egress": {"local_runtimes": ["mcp:mine"]}, "routing": {"classify": "runtime"}}
    config = effective(tct_home, user)
    assert config.egress.local_runtimes == ["mcp:ollama"]
    assert (
        config.routing.classify == "local" and config.models.mirror == "https://models.example.org"
    )
    path.write_text('[routing]\nclassify = "local"\n[allow]\nlocal_inference = false\n', "utf-8")
    routing = effective(tct_home).routing
    assert set(routing.model_dump().values()) == {"runtime"}


def test_sensitivity_is_floored_class_by_class_and_label_by_label(
    machine_policy: Write, tct_home: Path
) -> None:
    machine_policy(
        '[sensitivity]\ndefault = "mask"\n[sensitivity.labels]\n"Top Secret" = "block"\n'
        '[sensitivity.pii]\nperson = "block"\n'
    )
    user = {
        "sensitivity": {
            "labels": {"TOP SECRET": "allow", "Public": "allow", "Internal": "block"},
            "pii": {"email": "allow", "phone": "block"},
        }
    }
    rules = effective(tct_home, user).sensitivity
    assert rules.enabled and rules.default == "mask"  # any machine key turns it on
    assert (rules.pii.email, rules.pii.phone, rules.pii.iban, rules.pii.person) == (
        "mask", "block", "mask", "block",
    )  # fmt: skip
    assert rules.labels == {"top secret": "block", "public": "mask", "internal": "block"}


def test_enabled_false_alone_leaves_the_user_choice(machine_policy: Write, tct_home: Path) -> None:
    machine_policy("[sensitivity]\nenabled = false\n")
    assert effective(tct_home, {"sensitivity": {"enabled": True}}).sensitivity.enabled
    assert machinepolicy.load().locked() == []


def test_the_registry_beats_the_file_key_by_key_with_names_in_any_case(
    machine_policy: Write, registry: Any, tct_home: Path
) -> None:
    path = machine_policy('[approval]\nmode = "always"\n[egress]\nmode = "local_only"\n')
    key = machinepolicy.REGISTRY_KEY
    registry.set("HKLM", key, "Approval.Mode", "destructive_only")
    registry.set("HKLM", key, "allow.local_inference", 0)
    registry.set("HKLM", key, "allow.provider_hosts", ["*.openai.azure.com"])
    registry.set("HKLM", key, "Sensitivity.Labels.Top.Secret", "block")
    policy = machinepolicy.load()
    assert policy.rules["approval.mode"] == "destructive_only"
    assert policy.rules["allow.local_inference"] is False
    assert policy.rules["sensitivity.labels.top.secret"] == "block"  # a dot inside a label name
    assert policy.sources == {
        "approval.mode": "registry",
        "egress.mode": str(path),
        "allow.local_inference": "registry",
        "allow.provider_hosts": "registry",
        "sensitivity.labels.top.secret": "registry",
    }
    assert policy.note == f"{path}; registry"
    config = effective(tct_home)
    assert (config.approval.mode, config.egress.mode) == ("destructive_only", "local_only")


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("models.mirror", winregistry.OtherKind("b'x'")),  # REG_BINARY, REG_QWORD...
        ("allow.local_inference", 2),  # a REG_DWORD boolean is 0 or 1
        ("allow.profiles", "generic"),  # a list is a REG_MULTI_SZ
        ("approval.mode", 3),
        ("approval.colour", "blue"),
        ("schema", 2),
    ],
)
def test_a_registry_value_of_the_wrong_kind_fails_closed(
    registry: Any, tct_home: Path, name: str, value: Any
) -> None:
    if sys.platform == "win32" and isinstance(value, winregistry.OtherKind):
        import winreg  # ``set`` writes no such kind: write a real REG_BINARY

        where = registry._key("HKLM", machinepolicy.REGISTRY_KEY)
        with winreg.CreateKeyEx(*where, 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, name, 0, winreg.REG_BINARY, b"x")
    else:
        registry.set("HKLM", machinepolicy.REGISTRY_KEY, name, value)
    with pytest.raises(TctError) as caught:
        load_user_config(TctHome(tct_home))
    assert caught.value.code == ErrorCode.config_invalid
    assert "HKLM\\Software\\Policies\\telcontar" in caught.value.message
    assert "administrator" in caught.value.hint


@pytest.mark.parametrize(
    "text",
    [
        "[approval\n",  # not TOML
        '[approval]\nmode = "sometimes"\n',
        '[egress]\nmode = "local_only"\nunknown = 1\n',
        '[routing]\nnonsense = "local"\n',
        "schema = 2\n",
        '[allow]\nprovider_hosts = "x.example"\n',
    ],
)
def test_a_trusted_file_that_is_broken_fails_closed_and_names_itself(
    machine_policy: Write, tct_home: Path, text: str
) -> None:
    path = machine_policy(text)
    with pytest.raises(TctError) as caught:
        load_user_config(TctHome(tct_home))
    assert caught.value.code == ErrorCode.config_invalid
    assert str(path) in caught.value.message
    assert "administrator" in caught.value.hint and "delete" not in caught.value.hint


@pytest.mark.skipif(sys.platform == "win32" or os.getuid() == 0, reason="POSIX, not as root")
def test_a_file_a_user_wrote_is_ignored_even_broken(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, tct_home: Path
) -> None:
    path = tmp_path / "policy.toml"
    path.write_text('[approval\nmode = "always"\n', encoding="utf-8")
    monkeypatch.setattr(machinepolicy, "policy_file", lambda: path)
    assert machinepolicy.untrusted(path) == "is not owned by an administrator"
    assert load_user_config(TctHome(tct_home)).approval.mode == "policy"
    assert machinepolicy.load().note == f"ignored: {path} is not owned by an administrator"


# -- the commands --------------------------------------------------------------------------------


async def test_settings_show_what_is_locked_and_where_it_comes_from(
    machine_policy: Write, client: InProcessClient
) -> None:
    shown = await client.call("settings.get")
    assert shown["locked"] == [] and shown["machine_policy"] is None
    path = machine_policy(
        '[approval]\nmode = "never"\n[egress]\nmode = "allowed"\nlocal_runtimes = []\n'
        '[sensitivity.pii]\nemail = "allow"\nphone = "mask"\n'
        '[allow]\nlocal_inference = false\nprofiles = ["generic"]\n'
    )
    shown = await client.call("settings.get")  # the running engine follows the new file
    routing = [f"routing.{task}" for task in shown["routing"]]
    assert shown["locked"] == sorted(
        ["egress.local_runtimes", "sensitivity.enabled", "sensitivity.pii.phone", *routing]
    )
    assert shown["machine_policy"] == str(path)
    assert set(shown["routing"].values()) == {"runtime"}


async def test_a_save_the_policy_would_override_is_refused_whole_before_any_write(
    machine_policy: Write, client: InProcessClient
) -> None:
    path = machine_policy('[egress]\nmode = "local_only"\n[routing]\nclassify = "local"\n')
    asked = {"language": "fr", "routing": {"classify": "runtime"}}
    with pytest.raises(TctError) as caught:
        await client.call("settings.save", asked)
    assert locked(caught, "routing.classify") == {
        "setting": "routing.classify",
        "source": str(path),
    }
    with pytest.raises(TctError) as caught:
        await client.call("settings.save", {"egress": {"mode": "allowed"}})
    locked(caught, "egress.mode")
    path.write_text(
        '[approval]\nmode = "always"\n[egress]\nmode = "local_only"\n[routing]\nclassify = "local"\n'
    )
    with pytest.raises(TctError) as caught:
        await client.call("settings.save", {"approval_mode": "never"})
    locked(caught, "approval.mode")
    path.write_text('[egress]\nmode = "local_only"\n[routing]\nclassify = "local"\n')
    assert not client.engine.home.config_file.exists()
    saved = await client.call(  # the machine's own values, or stricter ones, are fine
        "settings.save",
        {"language": "fr", "routing": {"classify": "local"}, "egress": {"mode": "local_only"}},
    )
    assert saved["language"] == "fr" and saved["locked"] == ["egress.mode", "routing.classify"]


async def test_a_save_refused_by_no_local_inference_names_that_key(
    registry: Any, client: InProcessClient
) -> None:
    registry.set("HKLM", machinepolicy.REGISTRY_KEY, "allow.local_inference", 0)
    with pytest.raises(TctError) as caught:
        await client.call("settings.save", {"routing": {"entities": "local"}})
    assert locked(caught, "routing.entities")["source"] == "registry"
    await client.call("settings.save", {"routing": {"entities": "runtime"}})


async def test_providers_outside_the_allowlists_are_refused_when_set_and_when_used(
    machine_policy: Write, client: InProcessClient, tct_home: Path
) -> None:
    update_user_config(  # written before the policy came
        TctHome(tct_home),
        {
            "runtime": {"provider": "old"},
            "providers": {"old": {"base_url": "https://api.example.com", "model": "m"}},
        },
    )
    machine_policy('[allow]\nprovider_hosts = ["*.openai.azure.com"]\nmodels = ["gpt-5"]\n')
    for params, setting in (
        ({"base_url": "https://api.openai.com/v1", "model": "gpt-5"}, "allow.provider_hosts"),
        ({"base_url": "https://x.openai.azure.com", "model": "gpt-4o"}, "allow.models"),
    ):
        with pytest.raises(TctError) as caught:
            await client.engine.call("runtime.provider_set", {"id": "new", **params}, actor="cli")
        locked(caught, setting)
    assert "new" not in load_user_config(TctHome(tct_home)).providers
    await client.engine.call(
        "runtime.provider_set",
        {"id": "new", "base_url": "https://X.OpenAI.Azure.com/v1", "model": "gpt-5"},
        actor="cli",
    )
    with pytest.raises(TctError) as caught:
        providers.resolve(load_user_config(TctHome(tct_home)))
    locked(caught, "allow.provider_hosts")
    assert providers.resolve(load_user_config(TctHome(tct_home)), "new").model == "gpt-5"


async def test_a_profile_outside_the_allowlist_makes_no_base(
    machine_policy: Write, client: InProcessClient, tmp_path: Path
) -> None:
    machine_policy('[allow]\nprofiles = ["generic"]\n')
    (tmp_path / "a").mkdir()
    with pytest.raises(TctError) as caught:
        await client.call("kb.init", {"path": str(tmp_path / "a"), "profile": "is_it_project"})
    assert locked(caught, "allow.profiles")["source"] == str(machinepolicy.policy_file())
    assert "generic" in caught.value.hint and not (tmp_path / "a" / ".tct").exists()
    kb = await start(client, tmp_path / "a")  # generic, allowed
    shown = await client.call("profile.get", {"kb": kb})
    with pytest.raises(TctError) as caught:
        header = {**shown["header"], "extends": "research_papers"}
        await client.call("profile.save", {"kb": kb, "header": header, "body": "", "digest": None})
    locked(caught, "allow.profiles")
    with pytest.raises(TctError) as caught:
        await client.call("profile.check", {"kb": kb, "header": header})
    locked(caught, "allow.profiles")
    assert not (tmp_path / "a" / ".tct" / "profile.md").exists()
    await client.call(
        "profile.save", {"kb": kb, "header": shown["header"], "body": "", "digest": None}
    )


def test_no_model_is_downloaded_without_local_inference(
    machine_policy: Write, tct_home: Path
) -> None:
    machine_policy("[allow]\nlocal_inference = false\n")
    entry = next(iter(load_manifest().values()))
    with pytest.raises(TctError) as caught:
        store.pull(TctHome(tct_home), entry, "file:///nowhere")
    locked(caught, "allow.local_inference")
    assert not TctHome(tct_home).models_dir.exists()


@pytest.mark.parametrize(
    ("policy", "answers", "setting"),
    [
        (
            "[allow]\nlocal_inference = false\n",
            {"models": ["gliner25-multi-int4"]},
            "allow.local_inference",
        ),
        ('[allow]\nprofiles = ["generic"]\n', {"profile": "is_it_project"}, "allow.profiles"),
        (
            '[allow]\nprovider_hosts = ["llm.corp.example"]\n',
            {"provider": {"base_url": "https://api.example.com", "model": "m"}},
            "allow.provider_hosts",
        ),
    ],
)
def test_the_setup_plan_already_refuses_what_the_policy_forbids(
    machine_policy: Write,
    tct_home: Path,
    tmp_path: Path,
    policy: str,
    answers: dict[str, Any],
    setting: str,
) -> None:
    machine_policy(policy)
    (tmp_path / "base").mkdir()
    wizard = Setup(
        Answers.model_validate({**answers, "base": str(tmp_path / "base")}),
        TctHome(tct_home),
        InstallEnv(tmp_path / "user", sys.platform),
    )
    with pytest.raises(TctError) as caught:
        asyncio.run(run(wizard, apply=False))
    locked(caught, setting)


async def test_a_policy_of_local_only_blocks_doc_text_for_a_runtime(
    machine_policy: Write, tct_home: Path, tmp_path: Path
) -> None:
    machine_policy('[egress]\nmode = "local_only"\n')
    cm, client, kb = await build(tct_home, tmp_path)
    try:
        error = await refused(client, kb, "notes/contact.txt")
        assert error.data and error.data["reason"] == "local_only"
    finally:
        await cm.__aexit__(None, None, None)


def test_the_stamp_follows_the_file_and_the_registry(machine_policy: Write, registry: Any) -> None:
    before = machinepolicy.stamp()
    machine_policy('[egress]\nmode = "local_only"\n')
    after_file = machinepolicy.stamp()
    registry.set("HKLM", machinepolicy.REGISTRY_KEY, "egress.mode", "local_only")
    assert len({repr(before), repr(after_file), repr(machinepolicy.stamp())}) == 3
