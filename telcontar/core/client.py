"""``KbClient``: the one interface every facade uses (ADR-27).

A facade (CLI, MCP server, local app) never imports ``InProcessClient`` or the engine: it takes
a ``KbClient`` from ``connect()``. There are two: ``InProcessClient`` (the core inside the caller:
tests and ``--in-process``) and ``DaemonClient`` (the local daemon, started on demand). The same
contract tests run against both.

This module imports neither the engine nor the state layer at module level: ``tct mcp`` must
answer ``initialize`` fast, and a ``DaemonClient`` never needs them.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from pathlib import Path
from types import TracebackType
from typing import TYPE_CHECKING, Any, Protocol

from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.home import TctHome
from telcontar.core.jobs import TERMINAL_STATES, JobState
from telcontar.core.userconfig import UserConfig

if TYPE_CHECKING:
    from telcontar.core.engine import Engine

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


class ClientBase:
    """The calls every client builds from ``call``: open/close a base and follow a job."""

    async def call(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        raise NotImplementedError

    async def aclose(self) -> None:
        raise NotImplementedError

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

    async def __aenter__(self) -> ClientBase:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        await self.aclose()


class InProcessClient(ClientBase):
    """Runs the core inside the caller: tests, and ``tct --in-process``.

    Every call round-trips its parameters and its result through JSON, so a value that would
    not cross the daemon socket fails here, in a test, and not in the daemon.
    """

    def __init__(
        self,
        home: TctHome | None = None,
        config: UserConfig | None = None,
        *,
        engine: Engine | None = None,
    ) -> None:
        if engine is None:
            from telcontar.core.engine import Engine

            engine = Engine(home, config)
        self.engine = engine

    async def call(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        sent = _json_round_trip(params or {}, "params", ErrorCode.invalid_argument)
        result = await self.engine.call(method, sent)
        return _json_round_trip(result, "result", ErrorCode.internal)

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


def connect(
    *, user_home: Path | None = None, in_process: bool = False, client: str = "cli"
) -> KbClient:
    """The client a facade starts from.

    By default a ``DaemonClient``: it connects to the local daemon, starting it on the first call.
    With ``in_process`` the core runs inside the caller, with durable jobs per base (no daemon).
    ``user_home`` is the user's home folder, so that ``kb.init`` refuses to make a base of it.
    ``client`` names the facade (``cli``, ``mcp:<name>``, ``app``): it is the actor in the history.
    """
    if in_process:
        from telcontar.core.engine import Engine
        from telcontar.core.state.jobstore import RoutingJobStore

        return InProcessClient(engine=Engine(job_store=RoutingJobStore(), user_home=user_home))
    from telcontar.daemon.client import DaemonClient

    return DaemonClient(TctHome.from_env(), user_home=user_home, client=client)


def _json_round_trip(value: dict[str, Any], what: str, code: ErrorCode) -> dict[str, Any]:
    try:
        text = json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise TctError(code, f"the {what} are not JSON-serialisable: {exc}") from exc
    loaded = json.loads(text)
    assert isinstance(loaded, dict)
    return loaded
