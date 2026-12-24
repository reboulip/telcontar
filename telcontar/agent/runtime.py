"""The embedded runtime (ADR-05, D-05): a Pydantic AI agent whose only tools are telcontar's own
MCP facade, run in process over the engine (AL3a).

The model sees exactly what any MCP client sees, under its own ``mcp:*`` actor, so every
guardrail of the facade and the core applies to it unchanged. No other tool, no file reader,
no shell. Imported only when the runtime runs.
"""

from __future__ import annotations

from typing import Any

import pydantic_ai
from pydantic_ai import Agent
from pydantic_ai.mcp import MCPToolset

from telcontar.agent import providers
from telcontar.agent.client import EngineClient
from telcontar.agent.model import ReasoningEffortCompat, build_model
from telcontar.core.client import KbClient
from telcontar.core.engine import Engine
from telcontar.core.safety.keystore import KeyStore
from telcontar.core.userconfig import UserConfig
from telcontar.mcp.server import build_server

# It advertises a hosted service on every run. Typed Literal[True] upstream.
setattr(pydantic_ai, "BANNER_ENABLED", False)  # noqa: B010


async def decline(*_: Any) -> Any:
    """The default answer to a form: no. Nobody is there to answer it (a headless run), and a
    model never answers for the user. Every elicitation, form or URL, gets it."""
    from fastmcp.client.elicitation import ElicitResult

    return ElicitResult(action="decline")


def build_toolset(
    engine: Engine,
    actor: str,
    kb: str | None = None,
    lang: str = "en",
    elicitation_handler: Any = decline,
    seen_view: Any = None,
) -> MCPToolset[Any]:
    """telcontar's MCP server, in process, over ``engine`` as ``actor``. ``kb``: a base id or root.
    A handler is always registered (G0): the server then asks its forms, and gets an answer.
    ``seen_view`` is told each view a tool opens."""
    client = EngineClient(engine, actor, seen_view)

    async def factory(_client_name: str) -> KbClient:
        return client  # the actor is fixed: whatever name the MCP client gives does not count

    return MCPToolset(
        build_server(factory, lang, kb),
        id="telcontar",
        include_instructions=True,  # our own server: its instructions are trusted
        tool_error_behavior="failed",  # a refusal is shown to the model, never retried as an error
        elicitation_handler=elicitation_handler,
        init_timeout=30,
    )


def model_for(
    config: UserConfig, provider_id: str | None = None, store: KeyStore | None = None
) -> ReasoningEffortCompat:
    """The configured model: ``model_unavailable`` (with ``data.reason``) when it is not usable."""
    provider = providers.resolve(config, provider_id)
    key = providers.api_key(provider.id, store)
    return build_model(provider, key, config.runtime.reasoning_effort)


def build_agent(model: Any, toolset: MCPToolset[Any], **options: Any) -> Agent[None, str]:
    return Agent(model, toolsets=[toolset], **options)
