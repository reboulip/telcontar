"""The MCP facade: a stdio server that relays every tool call to the daemon (ARCH-02, ARCH-06).

It owns no state. It starts with nothing heavy imported and no connection: the daemon is
contacted (and started if needed) by the first tool call, so the host gets its ``initialize``
answer fast (startup budget, POC-2). A tool is a thin function: it passes its arguments to one
core command through ``Relay`` and returns the core result as structured content. Its output
schema is the Pydantic ``result`` model of that command, so the schema cannot drift from the core.

No ``from __future__ import annotations`` here: the SDK evaluates the annotations of a tool.
"""

import json
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Annotated, Any

from mcp.server.mcpserver import Context, MCPServer
from mcp_types import CallToolResult, TextContent, ToolAnnotations

from telcontar import __version__
from telcontar.core.client import KbClient
from telcontar.core.commands.status import KbStatus
from telcontar.core.errors import ErrorCode, TctError
from telcontar.mcp.strings import INSTRUCTIONS

ClientFactory = Callable[[str], Awaitable[KbClient]]
"""Makes the client for an MCP client name (the actor recorded in the base history)."""

READ_ONLY = ToolAnnotations(
    read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False
)


class Relay:
    """The one connection to the daemon, made on first use and kept for the whole session."""

    def __init__(self, factory: ClientFactory, default_kb: str | None = None) -> None:
        self._factory = factory
        self._client: KbClient | None = None
        self._default_kb = default_kb
        self._resolved = default_kb is not None

    async def call(self, ctx: Context, method: str, params: dict[str, Any]) -> CallToolResult:
        params = {key: value for key, value in params.items() if value is not None}
        try:
            client = await self._connect(ctx)
            named = "kb" in params
            if not named and (kb := await self._base(client)):
                params["kb"] = kb
            try:
                result = await client.call(method, params)
            except TctError as exc:
                if named or exc.code != ErrorCode.kb_not_found or not self._default_kb:
                    raise
                # The daemon restarted: it does not know the id it gave us. Open the base again.
                self._resolved = False
                params["kb"] = await self._base(client)
                result = await client.call(method, params)
        except TctError as exc:
            return failure(exc)
        return ok(result)

    async def _connect(self, ctx: Context) -> KbClient:
        if self._client is None:
            info = ctx.session.client_params.client_info if ctx.session.client_params else None
            self._client = await self._factory(info.name if info else "unknown")
        return self._client

    async def _base(self, client: KbClient) -> str | None:
        """The base to use when a call names none: ``--kb``, else the base holding the current
        folder (a host starts its servers in the project folder), else none (the daemon then
        uses the single open base, or says which choices exist)."""
        if not self._resolved:
            self._resolved = True
            try:
                self._default_kb = (await client.open_kb(str(Path.cwd())))["kb_id"]
            except TctError:
                self._default_kb = None
        return self._default_kb


def ok(result: dict[str, Any], text: str | None = None) -> CallToolResult:
    return CallToolResult(
        content=[TextContent(type="text", text=text or summarise(result))],
        structured_content=result,
    )


def failure(error: TctError) -> CallToolResult:
    """A structured error. The client does not validate it against the output schema."""
    wire = error.to_dict()
    return CallToolResult(
        content=[TextContent(type="text", text=json.dumps(wire, ensure_ascii=False))],
        structured_content=wire,
        is_error=True,
    )


def summarise(result: dict[str, Any]) -> str:
    """A short line for clients that show only the text. The facts are in the structured part."""
    if "job_id" in result and "state" in result:
        return f"job {result['job_id']}: {result['state']}"
    if "documents" in result and isinstance(result["documents"], dict):
        return f"{result['documents'].get('tracked', 0)} documents tracked"
    return "ok"


def build_server(
    factory: ClientFactory, lang: str = "en", default_kb: str | None = None
) -> MCPServer:
    relay = Relay(factory, default_kb)
    mcp = MCPServer(
        "telcontar",
        title="telcontar",
        version=__version__,
        instructions=INSTRUCTIONS[lang],
        log_level="WARNING",
    )

    @mcp.tool(title="Base status", annotations=READ_ONLY)
    async def kb_status(
        ctx: Context,
        kb: str | None = None,
        path: str | None = None,
        state: list[str] | None = None,
        type: str | None = None,
    ) -> Annotated[CallToolResult, KbStatus]:
        """Git-like state of the knowledge base: counts, last scan, running jobs, next steps."""
        return await relay.call(
            ctx, "kb.status", {"kb": kb, "path": path, "state": state or None, "type": type}
        )

    return mcp
