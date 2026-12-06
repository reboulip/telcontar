"""``KbClient``: the one interface every facade uses (ADR-27).

A facade (CLI, MCP server, local app) never imports ``InProcessClient`` or the engine: it takes
a ``KbClient``. Phase 29 has only ``InProcessClient``; Phase 31 adds ``DaemonClient`` behind the
same Protocol, and the same contract tests run against both.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from pathlib import Path
from types import TracebackType
from typing import Any, Protocol

from telcontar.core.engine import Engine
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.home import TctHome
from telcontar.core.jobs import TERMINAL_STATES, JobState
from telcontar.core.state.jobstore import RoutingJobStore
from telcontar.core.userconfig import UserConfig

_POLL_SECONDS = 0.02


class KbClient(Protocol):
    """Everything a facade may ask of the core. Results are plain JSON-ready dicts."""

    async def call(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]: ...

    async def open_kb(self, path: str | Path) -> dict[str, Any]: ...

    async def close_kb(self, kb: str) -> None: ...

    async def job_status(self, job_id: str) -> dict[str, Any]: ...

    async def job_cancel(self, job_id: str) -> dict[str, Any]: ...

    async def job_wait(self, job_id: str, timeout: float | None = None) -> dict[str, Any]: ...

    def subscribe(self) -> AsyncIterator[dict[str, Any]]: ...

    async def aclose(self) -> None: ...

    async def __aenter__(self) -> KbClient: ...

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None: ...


class InProcessClient:
    """Runs the core inside the caller: tests, and the CLI before a daemon exists.

    Every call round-trips its parameters and its result through JSON, so a value that would
    not cross the daemon socket fails here, in a test, and not in Phase 31.
    """

    def __init__(
        self,
        home: TctHome | None = None,
        config: UserConfig | None = None,
        *,
        engine: Engine | None = None,
    ) -> None:
        self.engine = engine if engine is not None else Engine(home, config)

    async def call(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        sent = _json_round_trip(params or {}, "params", ErrorCode.invalid_argument)
        result = await self.engine.call(method, sent)
        return _json_round_trip(result, "result", ErrorCode.internal)

    async def open_kb(self, path: str | Path) -> dict[str, Any]:
        return await self.call("kb.open", {"path": str(path)})

    async def close_kb(self, kb: str) -> None:
        await self.call("kb.close", {"kb": kb})

    async def job_status(self, job_id: str) -> dict[str, Any]:
        return await self.call("job.status", {"job_id": job_id})

    async def job_cancel(self, job_id: str) -> dict[str, Any]:
        return await self.call("job.cancel", {"job_id": job_id})

    async def job_wait(self, job_id: str, timeout: float | None = None) -> dict[str, Any]:
        """Poll until the job is final (``interrupted`` counts); raise ``TimeoutError`` on timeout."""

        async def poll() -> dict[str, Any]:
            while True:
                status = await self.job_status(job_id)
                if JobState(status["state"]) in TERMINAL_STATES:
                    return status
                await asyncio.sleep(_POLL_SECONDS)

        async with asyncio.timeout(timeout):
            return await poll()

    async def subscribe(self) -> AsyncIterator[dict[str, Any]]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self.engine.bind_loop(asyncio.get_running_loop())
        self.engine.add_listener(queue.put_nowait)
        try:
            while True:
                yield await queue.get()
        finally:
            self.engine.remove_listener(queue.put_nowait)

    async def aclose(self) -> None:
        await self.engine.aclose()

    async def __aenter__(self) -> InProcessClient:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        await self.aclose()


def connect(*, user_home: Path | None = None) -> InProcessClient:
    """The client a facade starts from: the core in this process, with durable jobs per base.

    ``user_home`` is the user's home folder, so that ``kb.init`` refuses to make a base of it.
    Phase 31 makes this return a client of the local daemon; the callers do not change.
    """
    return InProcessClient(engine=Engine(job_store=RoutingJobStore(), user_home=user_home))


def _json_round_trip(value: dict[str, Any], what: str, code: ErrorCode) -> dict[str, Any]:
    try:
        text = json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise TctError(code, f"the {what} are not JSON-serialisable: {exc}") from exc
    loaded = json.loads(text)
    assert isinstance(loaded, dict)
    return loaded
