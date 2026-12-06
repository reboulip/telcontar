"""Fixtures of the MCP facade tests: a real ``tct mcp`` process on stdio, over a real daemon."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from mcp import StdioServerParameters

from telcontar.core.home import TctHome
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
