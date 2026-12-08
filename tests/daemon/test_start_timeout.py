"""The handshake wait of a daemon just started (Gate G2: 5 s was too short on a managed PC)."""

from __future__ import annotations

import pytest

from telcontar.daemon.client import start_timeout


@pytest.mark.parametrize(
    ("value", "seconds"),
    [
        (None, 20.0),
        ("", 20.0),
        ("45", 45.0),
        ("0.5", 0.5),
        ("abc", 20.0),
        ("0", 20.0),
        ("-3", 20.0),
    ],
)
def test_the_wait_comes_from_the_environment_or_is_20_seconds(
    value: str | None, seconds: float
) -> None:
    assert start_timeout(value) == seconds
