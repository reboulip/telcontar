"""The contract with the runtime library (D-05): exact versions, the exact tool set, and no
heavy import outside the runtime. On a bump of ``pydantic-ai-slim``, run tests/agent and update
the versions here."""

from __future__ import annotations

import subprocess
import sys
from importlib.metadata import version

from telcontar.agent.runtime import build_toolset
from telcontar.core.client import InProcessClient
from telcontar.core.context import EMBEDDED_CHAT_CLIENT
from tests.mcp.test_server import TOOLS


def test_the_installed_versions_are_the_pinned_ones() -> None:
    assert version("pydantic-ai-slim") == "2.82.0"
    assert version("openai").split(".")[0] == "3"
    assert version("mcp").startswith("2.3.")
    assert version("fastmcp-slim").startswith("4.2.")


async def test_the_model_sees_exactly_the_tools_of_any_mcp_client(
    client: InProcessClient, kb: str
) -> None:
    toolset = build_toolset(client.engine, f"mcp:{EMBEDDED_CHAT_CLIENT}", kb)
    async with toolset:
        tools = await toolset.list_tools()
    assert {tool.name for tool in tools} == TOOLS  # no app-only tool, nothing of its own


def test_neither_the_core_nor_the_cli_imports_the_runtime() -> None:
    code = (
        "import sys\n"
        "from telcontar.core import commands\n"
        "import telcontar.cli.main\n"
        "commands.discover()\n"
        "print([m for m in ('pydantic_ai', 'openai', 'fastmcp', 'keyring', 'telcontar.agent.model')"
        " if m in sys.modules])\n"
    )
    out = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    ).stdout
    assert out.strip() == "[]"
