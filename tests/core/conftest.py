"""Fixtures shared by the core tests. ``TCT_HOME`` is isolated by the root conftest."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from telcontar.core.engine import Engine
from telcontar.core.home import TctHome
from tests.support.clock import FakeClock


@pytest.fixture
def fake_clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def home(tct_home: Path) -> TctHome:
    return TctHome(tct_home)


@pytest.fixture
async def engine(home: TctHome, fake_clock: FakeClock) -> AsyncIterator[Engine]:
    instance = Engine(home, clock=fake_clock)
    yield instance
    await instance.aclose()
