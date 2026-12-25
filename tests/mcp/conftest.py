"""How the MCP facade tests reach the facade, always over a real daemon.

``in_memory`` runs the facade in the test process: the default, because a ``tct mcp`` process costs about
3 seconds per client. ``server_params`` starts the real process on stdio: for the tests about its start,
its arguments, its folder or its streams, and one full journey per family of tools.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from mcp import StdioServerParameters
from mcp.server.mcpserver import MCPServer

from telcontar.core.client import KbClient
from telcontar.core.home import TctHome, user_home
from telcontar.daemon.client import DaemonClient
from telcontar.mcp.run import resolve_language
from telcontar.mcp.server import build_server
from tests.daemon.conftest import daemon_home  # noqa: F401  (a fixture the tests ask for)


def server_params(home: TctHome, *args: str, cwd: Path | None = None) -> StdioServerParameters:
    """How a host starts ``tct mcp`` for ``home``. The daemon is real: no in-process shortcut."""
    env = {k: v for k, v in os.environ.items() if k != "TCT_IN_PROCESS"}
    env["TCT_HOME"] = str(home.root)
    return StdioServerParameters(
        command=sys.executable,
        args=["-m", "telcontar", "mcp", *args],
        env=env,
        cwd=str(cwd) if cwd else None,
    )


def in_memory(home: TctHome, *, cwd: Path | None = None) -> MCPServer:
    """The facade of ``tct mcp`` started in ``cwd``, without its process (see ``mcp.run.run``)."""
    kb = str(cwd) if cwd else None

    async def factory(client_name: str) -> KbClient:
        return DaemonClient(home, user_home=user_home(), client=f"mcp:{client_name}")

    return build_server(factory, resolve_language(None, kb), kb)
