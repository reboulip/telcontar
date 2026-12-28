"""Providers and keys: the four user-only ``runtime.*`` commands, and why a provider is not
usable (``model_unavailable`` with ``data.reason``). A key goes in, never comes out."""

from __future__ import annotations

import json
from typing import Any

import pytest

from telcontar.agent import providers
from telcontar.core.client import InProcessClient
from telcontar.core.context import EMBEDDED_CHAT_CLIENT
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.safety.keystore import KeyStore
from telcontar.core.userconfig import UserConfig, load_user_config
from tests.agent.conftest import KEY, config_for
from tests.support.fake_llm import FakeLLM
from tests.support.keyring import FailingKeyring, InMemoryKeyring

CHAT = f"mcp:{EMBEDDED_CHAT_CLIENT}"


async def call(client: InProcessClient, method: str, actor: str = "cli", **params: Any) -> Any:
    return await client.engine.call(method, params, actor=actor)


def reason(config: UserConfig, store: KeyStore | None = None) -> str:
    with pytest.raises(TctError) as caught:
        providers.api_key(providers.resolve(config).id, store or KeyStore(InMemoryKeyring()))
    assert caught.value.code == ErrorCode.model_unavailable
    return str(caught.value.data["reason"])


def test_each_unusable_configuration_says_why() -> None:
    assert reason(UserConfig()) == "no_provider"
    assert reason(UserConfig.model_validate({"runtime": {"provider": "x"}})) == "unknown_provider"
    for url in ("http://example.com/v1", "ftp://a", None):
        broken = config_for("https://a")
        broken.providers["fake"].base_url = url
        assert reason(broken) == "bad_base_url"
    nameless = config_for("http://localhost:8080/v1")  # http to this machine is fine
    nameless.providers["fake"].model = None
    assert reason(nameless) == "no_model"
    assert reason(config_for("http://127.0.0.1:1/v1")) == "no_key"


def test_without_a_keyring_the_key_is_not_read_elsewhere() -> None:
    with pytest.raises(TctError) as caught:
        providers.api_key("fake", KeyStore(FailingKeyring()))
    assert caught.value.code == ErrorCode.keyring_unavailable


async def test_a_provider_is_set_listed_and_keyed_by_the_user_only(
    client: InProcessClient, keyring_backend: InMemoryKeyring
) -> None:
    listed = await call(
        client,
        "runtime.provider_set",
        id="azure",
        base_url="https://acme.openai.azure.com",
        model="gpt-5",
        api_version="2025-01-01",
        price_input_per_m=1.25,
        use=True,
    )
    assert listed["active"] == "azure" and client.engine.config.runtime.provider == "azure"
    (row,) = listed["providers"]
    assert (row["model"], row["has_key"], row["price_input_per_m"]) == ("gpt-5", False, 1.25)
    stored = await call(client, "runtime.key_set", provider="azure", key=KEY)
    assert stored == {"provider": "azure", "stored": True}
    assert keyring_backend.entries[("telcontar.provider.azure", "api_key")] == KEY
    again = await call(client, "runtime.providers")
    assert again["providers"][0]["has_key"] is True
    assert KEY not in json.dumps([listed, stored, again])
    # A replace removes what it leaves unset, and keeps the provider in use.
    await call(client, "runtime.provider_set", id="azure", base_url="https://other.example")
    entry = load_user_config(client.engine.home).providers["azure"]
    assert (entry.base_url, entry.model, entry.api_version) == ("https://other.example", None, None)
    assert load_user_config(client.engine.home).runtime.provider == "azure"


@pytest.mark.parametrize(
    ("method", "params"),
    [
        ("runtime.providers", {}),
        ("runtime.provider_set", {"id": "x", "base_url": "https://x"}),
        ("runtime.provider_remove", {"id": "x"}),
        ("runtime.key_set", {"provider": "x", "key": KEY}),
        ("runtime.check", {}),
    ],
)
async def test_no_model_touches_the_providers(
    client: InProcessClient, keyring_backend: InMemoryKeyring, method: str, params: Any
) -> None:
    for actor in (CHAT, "mcp:claude-desktop"):
        with pytest.raises(TctError) as caught:
            await call(client, method, actor, **params)
        assert caught.value.code == ErrorCode.approval_required
    assert keyring_backend.writes() == [] and not client.engine.home.config_file.exists()


async def test_a_removed_provider_takes_its_key_and_leaves_none_in_use(
    client: InProcessClient, keyring_backend: InMemoryKeyring
) -> None:
    for name in ("one", "two"):
        await call(client, "runtime.provider_set", id=name, base_url="https://x", use=True)
        await call(client, "runtime.key_set", provider=name, key=KEY)
    left = await call(client, "runtime.provider_remove", id="one")
    assert [p["id"] for p in left["providers"]] == ["two"] and left["active"] == "two"
    left = await call(client, "runtime.provider_remove", id="two")
    assert left == {"providers": [], "active": None}  # never another endpoint in its place
    assert not [service for service, _ in keyring_backend.entries if ".provider." in service]
    with pytest.raises(TctError) as caught:
        await call(client, "runtime.provider_remove", id="two")
    assert caught.value.code == ErrorCode.invalid_argument
    # an id written by hand that no key can have
    client.engine.home.config_file.write_text('[providers.Azure]\nbase_url = "https://x"\n')
    client.engine.config = load_user_config(client.engine.home)
    assert (await call(client, "runtime.provider_remove", id="Azure"))["providers"] == []


async def test_without_a_keyring_the_provider_stays(
    client: InProcessClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    await call(client, "runtime.provider_set", id="one", base_url="https://x")
    monkeypatch.setattr(providers, "make_keystore", lambda: KeyStore(FailingKeyring()))
    with pytest.raises(TctError) as caught:
        await call(client, "runtime.provider_remove", id="one")
    assert caught.value.code == ErrorCode.keyring_unavailable
    assert "one" in load_user_config(client.engine.home).providers  # its key is not lost


async def test_a_key_needs_https_or_this_machine(client: InProcessClient) -> None:
    with pytest.raises(TctError) as caught:
        await call(client, "runtime.provider_set", id="x", base_url="http://example.com/v1")
    assert caught.value.code == ErrorCode.invalid_argument
    with pytest.raises(TctError):
        await call(client, "runtime.provider_set", id="Not An Id", base_url="https://x")


async def test_the_check_sends_one_request_and_reports_the_effort_kept(
    client: InProcessClient, keyring_backend: InMemoryKeyring
) -> None:
    with FakeLLM(key=KEY, reject="param") as fake:
        client.engine.config = config_for(fake.url, reasoning_effort="high")
        with pytest.raises(TctError) as caught:
            await call(client, "runtime.check")
        assert caught.value.data["reason"] == "no_key"
        await call(client, "runtime.key_set", provider="fake", key="sk-wrong")
        with pytest.raises(TctError) as caught:
            await call(client, "runtime.check")
        assert caught.value.data["reason"] == "bad_key" and "sk-wrong" not in str(caught.value)
        await call(client, "runtime.key_set", provider="fake", key=KEY)
        checked = await call(client, "runtime.check")
    assert checked == {"provider": "fake", "model": "fake-model", "reasoning_effort": None}
    assert [r["reasoning_effort"] for r in fake.requests][-2:] == ["high", None]


async def test_an_endpoint_that_does_not_answer_is_unreachable(
    client: InProcessClient, keyring_backend: InMemoryKeyring
) -> None:
    with FakeLLM() as fake:
        url = fake.url  # the port is closed once the fake stops
    client.engine.config = config_for(url)
    await call(client, "runtime.key_set", provider="fake", key=KEY)
    with pytest.raises(TctError) as caught:
        await call(client, "runtime.check")
    assert caught.value.data["reason"] == "unreachable"
