"""``EngineClient``: the core as the embedded runtime's MCP facade sees it (AL3a).

The runtime runs the telcontar MCP server in process, over this client. Every call runs on the
engine's own loop (the daemon's), whatever loop the runtime runs on, under a fixed ``mcp:*`` actor:
the runtime is an AI client like any other, with no more rights than one.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable
from typing import Any

from telcontar.core.client import ClientBase, _json_round_trip  # pyright: ignore[reportPrivateUsage]
from telcontar.core.engine import Engine
from telcontar.core.errors import ErrorCode


class EngineClient(ClientBase):
    """Calls ``engine`` as ``actor``. Closing it never closes the engine, which is not its own."""

    def __init__(
        self,
        engine: Engine,
        actor: str,
        seen_view: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        if not actor.startswith("mcp:"):
            raise ValueError("the embedded runtime is an mcp:<client> actor")
        self.engine = engine
        self.actor = actor
        self.seen_view = seen_view
        """Told each view the facade opens (``view.link``) and each profile draft that passed its
        checks (it has no page of its own): the app shows them in place."""

    async def call(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        sent = _json_round_trip(params or {}, "params", ErrorCode.invalid_argument)
        if method == "view.link":  # the daemon's, not a command: it starts the view server
            if self.seen_view is not None:
                self.seen_view(sent)
            if self.engine.view_link is not None:
                return await self.engine.on_loop(self.engine.view_link(sent))
        result = await self.engine.on_loop(self.engine.call(method, sent, actor=self.actor))
        if method == "profile.check" and result["valid"] and self.seen_view is not None:
            file = await self.engine.on_loop(
                self.engine.call("profile.get", {"kb": sent.get("kb")}, actor=self.actor)
            )  # its digest: a save refuses the draft if the user changed the file since
            draft = {
                "header": sent["header"],
                "body": sent.get("body", ""),
                "digest": file["digest"],
            }
            self.seen_view({"view": "profile", "id": "draft", "draft": draft})
        return _json_round_trip(result, "result", ErrorCode.internal)

    async def subscribe(self) -> AsyncIterator[dict[str, Any]]:
        # Unlike InProcessClient, never bind the engine to this loop: its events stay on its own.
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        loop = asyncio.get_running_loop()

        def listener(event: dict[str, Any]) -> None:
            try:
                loop.call_soon_threadsafe(queue.put_nowait, event)
            except RuntimeError:  # this subscriber's loop is closed
                pass

        self.engine.add_listener(listener)
        try:
            while True:
                yield await queue.get()
        finally:
            self.engine.remove_listener(listener)

    async def aclose(self) -> None:
        return None

    async def __aenter__(self) -> EngineClient:
        return self
