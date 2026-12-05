"""The ``client`` fixture of the contract suite.

Phase 29 has only ``InProcessClient``. Phase 31 adds ``DaemonClient`` to the same parameter
list, so every test below runs against both.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from telcontar.core.client import InProcessClient, KbClient
from telcontar.core.home import TctHome


@pytest.fixture(params=["in-process"])
async def client(request: pytest.FixtureRequest, tct_home: Path) -> AsyncIterator[KbClient]:
    async with InProcessClient(TctHome(tct_home)) as instance:
        yield instance
