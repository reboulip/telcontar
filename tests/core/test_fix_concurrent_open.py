"""Two concurrent ``kb.open`` of one base must not leave it read-only for good."""

from __future__ import annotations

import asyncio
import threading
from pathlib import Path
from typing import Any

import pytest

from telcontar.core.commands import kb as kb_command
from telcontar.core.engine import Engine
from telcontar.core.repository.base import KnowledgeBase
from tests.support.scan import build_tree, open_client

PATIENCE = 1.0  # seconds the writer waits for a read-only opener to register (the unfixed race)


async def test_two_concurrent_opens_leave_the_base_writable(
    tct_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = tmp_path / "base"
    build_tree(base, 2)
    read_only_registered = threading.Event()
    real_open, real_register = kb_command.open_base, Engine.register_kb

    def open_base(*args: Any, **kwargs: Any) -> KnowledgeBase:
        handle = real_open(*args, **kwargs)
        if not handle.read_only:
            # Hold the writer back until the read-only opener registered, as an unlucky schedule
            # would. With the open serialised that never happens: the wait times out and the
            # writer goes on first.
            read_only_registered.wait(PATIENCE)
        return handle

    def register_kb(self: Engine, handle: Any) -> Any:
        registered = real_register(self, handle)
        if handle.read_only:
            read_only_registered.set()
        return registered

    monkeypatch.setattr(kb_command, "open_base", open_base)
    monkeypatch.setattr(Engine, "register_kb", register_kb)
    async with open_client(tct_home) as client:
        await client.call("kb.init", {"path": str(base)})
        first, second = await asyncio.gather(
            client.call("kb.open", {"path": str(base)}),
            client.call("kb.open", {"path": str(base)}),
        )
        assert first["kb_id"] == second["kb_id"]
        (handle,) = client.engine.open_kbs()
        assert isinstance(handle, KnowledgeBase) and not handle.read_only
        assert [r["read_only"] for r in (first, second)] == [False, False]
