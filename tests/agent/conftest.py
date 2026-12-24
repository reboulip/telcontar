"""Fixtures of the embedded-runtime tests: no socket leaves this machine, a base, a provider."""

from __future__ import annotations

import socket
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

import pytest

from telcontar.agent import providers
from telcontar.core.client import InProcessClient
from telcontar.core.safety.keystore import KeyStore
from telcontar.core.userconfig import UserConfig
from tests.support.fake_llm import FakeLLM
from tests.support.keyring import InMemoryKeyring
from tests.support.scan import build_tree, open_client, scan_result, start

LOOPBACK = {"127.0.0.1", "::1", "localhost"}
KEY = "sk-test-not-a-real-key"


@pytest.fixture(autouse=True)
def _loopback_only(monkeypatch: pytest.MonkeyPatch) -> None:
    """A test that tries to reach a real provider fails instead of spending money."""

    def guard(real: Any) -> Any:
        def connect(self: socket.socket, address: Any) -> Any:
            if self.family in (socket.AF_INET, socket.AF_INET6) and address[0] not in LOOPBACK:
                raise AssertionError(f"a test tried to reach {address[0]}")
            return real(self, address)

        return connect

    monkeypatch.setattr(socket.socket, "connect", guard(socket.socket.connect))
    monkeypatch.setattr(socket.socket, "connect_ex", guard(socket.socket.connect_ex))


@pytest.fixture
def keyring_backend(monkeypatch: pytest.MonkeyPatch) -> InMemoryKeyring:
    backend = InMemoryKeyring()
    monkeypatch.setattr(providers, "make_keystore", lambda: KeyStore(backend))
    return backend


@pytest.fixture
def fake_llm() -> Iterator[FakeLLM]:
    with FakeLLM() as fake:
        yield fake


@pytest.fixture
async def client(tct_home: Path) -> AsyncIterator[InProcessClient]:
    async with open_client(tct_home) as instance:
        yield instance


@pytest.fixture
async def kb(client: InProcessClient, tmp_path: Path) -> str:
    base = tmp_path / "base"
    build_tree(base, 2)
    kb_id = await start(client, base, "is_it_project")
    await scan_result(client, kb_id)
    return kb_id


def config_for(url: str, api: str = "chat_completions", **runtime: Any) -> UserConfig:
    return UserConfig.model_validate(
        {
            "runtime": {"provider": "fake", **runtime},
            "providers": {"fake": {"base_url": url, "model": "fake-model", "api": api}},
        }
    )
