"""The ``client`` fixture of the contract suite: every test below runs against both clients."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from telcontar.core.client import InProcessClient, KbClient
from telcontar.core.home import TctHome
from telcontar.daemon.client import DaemonClient
from tests.daemon.conftest import daemon_home  # noqa: F401  (a fixture the daemon param asks for)


@pytest.fixture(params=["in-process", "daemon"])
async def client(request: pytest.FixtureRequest, tct_home: Path) -> AsyncIterator[KbClient]:
    if request.param == "daemon":
        home: TctHome = request.getfixturevalue("daemon_home")
        async with DaemonClient(home) as remote:
            yield remote
        return
    async with InProcessClient(TctHome(tct_home)) as instance:
        yield instance
