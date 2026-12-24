"""Back-compat: an MCP SDK 1.x client (its own environment, ``client_v1/``) against ``tct mcp``.

It needs ``uv`` and the network to build that environment, so it is ``slow`` (CI runs it).
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from telcontar.core.home import TctHome
from telcontar.daemon.client import DaemonClient
from tests.support.scan import build_tree

CLIENT = Path(__file__).parent / "client_v1"

pytestmark = pytest.mark.slow


@pytest.mark.skipif(shutil.which("uv") is None, reason="uv builds the SDK 1.x environment")
async def test_an_sdk_1x_client_gets_the_same_surface(daemon_home: TctHome, tmp_path: Path) -> None:
    base = tmp_path / "base"
    build_tree(base, 5)
    async with DaemonClient(daemon_home) as daemon:
        await daemon.call("kb.init", {"path": str(base)})
        await daemon.open_kb(base)
    env = {k: v for k, v in os.environ.items() if not k.startswith("VIRTUAL_ENV")}
    result = await asyncio.to_thread(
        subprocess.run,
        [
            "uv",
            "run",
            "--project",
            str(CLIENT),
            "python",
            str(CLIENT / "drive.py"),
            sys.executable,
            str(daemon_home.root),
            str(base),
        ],  # fmt: skip
        capture_output=True,
        text=True,
        timeout=600,
        env=env,
    )
    assert result.returncode == 0, result.stderr[-2000:]
    checks = json.loads(result.stdout.strip().splitlines()[-1])
    assert checks and all(checks.values()), {k: v for k, v in checks.items() if not v}
