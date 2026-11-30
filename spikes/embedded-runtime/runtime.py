"""The embedded runtime in small: a Pydantic AI agent on the telcontar MCP facade (POC-4).

The agent gets the MCP server's tools and deferred skills, nothing else: no shell, no file tool.
"""

import sys
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path
from typing import Any

from fastmcp import Client
from fastmcp.client.transports import StdioTransport
from pydantic_ai import Agent
from pydantic_ai.capabilities import Capability
from pydantic_ai.exceptions import ModelAPIError
from pydantic_ai.mcp import MCPToolset
from pydantic_ai.models import Model
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.models.wrapper import WrapperModel
from pydantic_ai.providers.azure import AzureProvider
from pydantic_ai.providers.openai import OpenAIProvider
from pydantic_ai_skills import SkillsCapability

HERE = Path(__file__).resolve().parent
POC2 = HERE.parent / "mcp-sdk-v2"
SERVER_PYTHON = POC2 / ".venv" / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
SERVER_SCRIPT = POC2 / "server.py"
SKILLS_DIR = HERE / "skills"
_OMIT = "<omit>"


class ReasoningEffortCompat(WrapperModel):
    """Port of the 1.x ``reasoning_effort`` retry ladder (``host/llm.py``).

    A 400 about ``reasoning_effort`` downgrades once and stays downgraded: a rejection that
    mentions tools retries with ``"none"``; otherwise the parameter is left out. One way only.
    """

    def __init__(self, wrapped: Model, effort: str | None) -> None:
        super().__init__(wrapped)
        self.effort = effort
        self._override: str | None = None
        self.downgrades: list[tuple[str, str]] = []

    def _sent(self) -> str | None:
        if self._override == _OMIT:
            return None
        return self._override or self.effort or None

    def _with_effort(self, settings: Any) -> Any:
        merged = dict(settings or {})
        merged.pop("openai_reasoning_effort", None)
        if sent := self._sent():
            merged["openai_reasoning_effort"] = sent
        return merged

    def _downgrade(self, exc: ModelAPIError, sent: str | None, has_tools: bool) -> bool:
        text = f"{exc} {getattr(exc, 'body', '')}".lower()
        if "reasoning_effort" not in text:
            return False
        if has_tools and "tool" in text and sent != "none":
            self._override = "none"
        elif sent is not None:
            self._override = _OMIT
        else:
            return False
        self.downgrades.append((sent or "unset", self._sent() or "omitted"))
        return True

    @staticmethod
    def _has_tools(params: Any) -> bool:
        return bool(params.function_tools or params.output_tools)

    async def request(self, messages, model_settings, model_request_parameters):
        while True:
            sent = self._sent()
            try:
                return await super().request(
                    messages, self._with_effort(model_settings), model_request_parameters
                )
            except ModelAPIError as exc:
                if not self._downgrade(exc, sent, self._has_tools(model_request_parameters)):
                    raise

    @asynccontextmanager
    async def request_stream(
        self, messages, model_settings, model_request_parameters, run_context=None
    ) -> AsyncIterator[Any]:
        async with AsyncExitStack() as stack:
            while True:
                sent = self._sent()
                try:
                    # The 400 arrives on entering, before any token is yielded.
                    stream = await stack.enter_async_context(
                        super().request_stream(
                            messages,
                            self._with_effort(model_settings),
                            model_request_parameters,
                            run_context,
                        )
                    )
                    break
                except ModelAPIError as exc:
                    if not self._downgrade(exc, sent, self._has_tools(model_request_parameters)):
                        raise
            yield stream


def build_model(
    base_url: str,
    api_key: str,
    model_name: str,
    api_version: str | None = None,
    reasoning_effort: str | None = None,
) -> ReasoningEffortCompat:
    """Any OpenAI-compatible endpoint; an ``api_version`` selects the Azure client.

    Always pass the endpoint and the key: with ``None`` the SDK reads them from the env.
    """
    if not base_url or not api_key:
        raise ValueError("base_url and api_key are required")
    if api_version:
        provider: Any = AzureProvider(
            azure_endpoint=base_url, api_version=api_version, api_key=api_key
        )
    else:
        provider = OpenAIProvider(base_url=base_url, api_key=api_key)
    # For some model names Pydantic AI refuses "tools while reasoning is on" before sending
    # anything, and the ladder never sees it. Switch that check off: the endpoint decides.
    chat = OpenAIChatModel(
        model_name,
        provider=provider,
        profile={"openai_chat_function_tools_require_reasoning_off": False},
    )
    return ReasoningEffortCompat(chat, reasoning_effort)


def server_transport(env: dict[str, str], *server_args: str) -> StdioTransport:
    """Spawn the POC-2 server. ``env`` is added to the MCP SDK's short default list only."""
    return StdioTransport(
        command=str(SERVER_PYTHON),
        args=[str(SERVER_SCRIPT), *server_args],
        env=env,
        keep_alive=False,  # the default keeps the subprocess alive after the context exits
    )


def build_toolset(server: Any, elicitation_handler: Any = None, mode: str = "auto") -> MCPToolset:
    """``server``: a transport, or an in-process ``MCPServer`` instance."""
    options: dict[str, Any] = {
        "id": "telcontar",
        "include_instructions": True,  # off by default; our own server is trusted
        "tool_error_behavior": "failed",  # a refused plan must not become a model retry
    }
    if mode == "auto":
        return MCPToolset(
            server, elicitation_handler=elicitation_handler, init_timeout=30, **options
        )
    client = Client(server, elicitation_handler=elicitation_handler, mode=mode, init_timeout=30)
    return MCPToolset(client, **options)


def skills_capability() -> SkillsCapability:
    # resources / scripts default to True and would add a file reader and a script runner.
    return SkillsCapability(SKILLS_DIR, resources=False, scripts=False)


def core_skill_capabilities() -> list[Capability]:
    """The same skills with ``pydantic-ai-slim`` only: no extra package, no file tool.

    Reads flat ``key: value`` frontmatter, which is all the POC skill has.
    """
    found = []
    for path in sorted(SKILLS_DIR.glob("*/SKILL.md")):
        _, head, body = path.read_text(encoding="utf-8").split("---", 2)
        meta = dict(line.split(":", 1) for line in head.strip().splitlines())
        found.append(
            Capability(
                id=meta["name"].strip(),
                description=meta["description"].strip(),
                instructions=body.strip(),
                defer_loading=True,
            )
        )
    return found


def default_skill_capabilities() -> list[Any]:
    # pydantic-ai-skills builds a POSIX-only workspace and cannot start on Windows.
    if sys.platform == "win32":
        return core_skill_capabilities()
    return [skills_capability()]


def build_agent(model: Model, toolset: MCPToolset, capabilities: list[Any] | None = None) -> Agent:
    return Agent(
        model, toolsets=[toolset], capabilities=capabilities or default_skill_capabilities()
    )
