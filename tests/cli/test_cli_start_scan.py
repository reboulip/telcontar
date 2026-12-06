"""``start_scan``: a scan that already runs is joined, not refused."""

from __future__ import annotations

from typing import Any

import pytest

from telcontar.cli.app import start_scan
from telcontar.core.errors import ErrorCode, TctError


class _Client:
    def __init__(self, outcome: TctError | dict[str, Any]) -> None:
        self.outcome = outcome
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def call(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        self.calls.append((method, params))
        if isinstance(self.outcome, TctError):
            raise self.outcome
        return self.outcome


async def test_a_new_scan_returns_its_job_id() -> None:
    client = _Client({"job_id": "J1"})
    assert await start_scan(client, "KB1") == "J1"  # type: ignore[arg-type]
    assert client.calls == [("kb.scan", {"kb": "KB1"})]


async def test_a_scan_that_already_runs_is_joined() -> None:
    busy = TctError(ErrorCode.job_running, "busy", "wait", {"job_id": "J7"})
    assert await start_scan(_Client(busy), "KB1") == "J7"  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "error",
    [
        TctError(ErrorCode.job_running, "busy without a job id"),
        TctError(ErrorCode.kb_read_only, "read only"),
    ],
)
async def test_any_other_error_is_raised(error: TctError) -> None:
    with pytest.raises(TctError) as caught:
        await start_scan(_Client(error), "KB1")  # type: ignore[arg-type]
    assert caught.value is error
