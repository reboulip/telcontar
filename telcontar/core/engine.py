"""The engine: dispatches commands, owns the open bases, the job runner and the event fan-out.

Handlers are synchronous. The engine runs each one on a worker thread, so the event loop of the
caller (a CLI, the daemon, an MCP facade) never blocks. A write command on a base holds that
base's ``RLock``: writes to one base are serialised, reads are not.

The engine never reads ``TCT_HOME`` itself: it gets a ``TctHome`` (or builds one from the
environment once, at construction).
"""

from __future__ import annotations

import asyncio
import logging
import os
import threading
from collections.abc import Callable, Coroutine
from concurrent.futures import ThreadPoolExecutor
from contextlib import AbstractContextManager, nullcontext
from functools import partial
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ValidationError
from pydantic_core import PydanticSerializationError

from telcontar.core import commands, machinepolicy
from telcontar.core.clock import Clock, now_iso, utc_now
from telcontar.core.commands import Command
from telcontar.core.context import CallContext, KbHandle, Listener
from telcontar.core.errors import INTERNAL_HINT, ErrorCode, TctError
from telcontar.core.home import TctHome
from telcontar.core.ids import is_ulid
from telcontar.core.jobs import JobRunner, JobStore
from telcontar.core.repository.base import refusal
from telcontar.core.userconfig import UserConfig, load_user_config

logger = logging.getLogger(__name__)


class Engine:
    """Command dispatch, open-base table, jobs and events for one process."""

    def __init__(
        self,
        home: TctHome | None = None,
        config: UserConfig | None = None,
        *,
        clock: Clock = utc_now,
        job_store: JobStore | None = None,
        max_workers: int = 8,
        user_home: Path | None = None,
        auto_resume: bool = False,
    ) -> None:
        self.home = home if home is not None else TctHome.from_env()
        self._config_stamp: object = None
        self._config = UserConfig()
        self.config = config if config is not None else load_user_config(self.home)
        self.clock = clock
        # The user's home directory, told by the facade (the CLI), so kb.init can refuse it.
        # The core never looks it up itself.
        self.user_home = user_home
        # A long-lived process (the daemon) resumes the jobs a crash or a stop left interrupted as soon
        # as their base opens. The CLI in-process keeps them for the next `tct scan`.
        self.auto_resume = auto_resume
        commands.discover()
        self._executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="tct-call")
        self._state = threading.Lock()
        self.open_lock = threading.Lock()  # serialises ``kb.open``: check, open, register
        self._kbs: dict[str, KbHandle] = {}
        self._kb_locks: dict[str, threading.RLock] = {}
        self._listeners: list[Listener] = []
        self._loop: asyncio.AbstractEventLoop | None = None
        self._closed = False
        # The store the runner uses. ``kb.open`` looks at it: a routing store gets the open base's
        # own job table attached, so jobs survive a restart.
        self.job_store = job_store
        self.jobs = JobRunner(
            clock=clock,
            emit=self.emit,
            store=job_store,
            write_lock=self.kb_lock,
            explain=self._explain,
        )
        # The daemon's ``view.link`` (it serves the views), for the embedded runtime's facade.
        self.view_link: Callable[[dict[str, Any]], Coroutine[Any, Any, dict[str, Any]]] | None = (
            None
        )

    # -- open bases ---------------------------------------------------------------------------

    def register_kb(self, handle: KbHandle) -> KbHandle:
        """Add an open base. If that base is already registered, return the registered handle."""
        with self._state:
            return self._kbs.setdefault(handle.kb_id, handle)

    def _explain(self, kb_id: str | None, exc: BaseException) -> TctError | None:
        """The cause of a failure in a base that the user can act on, if there is one."""
        with self._state:
            kb = self._kbs.get(kb_id or "")
        return None if kb is None else refusal(kb.root, exc)

    def unregister_kb(self, kb_id: str) -> KbHandle | None:
        """Forget an open base and return its handle (the caller closes it)."""
        with self._state:
            return self._kbs.pop(kb_id, None)

    def open_kbs(self) -> list[KbHandle]:
        with self._state:
            return list(self._kbs.values())

    def resolve_kb(self, ref: str | None) -> KbHandle:
        """Find an open base by id or by root path. No ref works if exactly one base is open."""
        with self._state:
            handles = list(self._kbs.values())
        if ref is None:
            if len(handles) == 1:
                return handles[0]
            raise TctError(
                ErrorCode.kb_not_found,
                "no base was named and " + ("none is open" if not handles else "several are open"),
                "Pass `kb` (a base id or its root path).",
            )
        if is_ulid(ref.upper()):
            for handle in handles:
                if handle.kb_id == ref.upper():
                    return handle
        else:
            wanted = _path_key(Path(ref))
            for handle in handles:
                if _path_key(handle.root) == wanted:
                    return handle
        raise TctError(
            ErrorCode.kb_not_found,
            f"no open base matches {ref!r}",
            "Open it first (kb.open).",
        )

    def kb_lock(self, kb_id: str | None) -> AbstractContextManager[Any]:
        """The write lock of a base (a no-op for ``None``)."""
        if kb_id is None:
            return nullcontext()
        with self._state:
            return self._kb_locks.setdefault(kb_id, threading.RLock())

    # -- the user's config ---------------------------------------------------------------------

    @property
    def config(self) -> UserConfig:
        """The user's ``config.toml`` with the machine policy applied, read again once either
        changed: ``tct setup``, an editor or an administrator writes them while the daemon runs."""
        stamp = self._stamp_config()
        if stamp != self._config_stamp:
            self._config, self._config_stamp = load_user_config(self.home), stamp
        return self._config

    @config.setter
    def config(self, value: UserConfig) -> None:
        self._config, self._config_stamp = value, self._stamp_config()

    def _stamp_config(self) -> object:
        return _stamp(self.home.config_file), machinepolicy.stamp()

    # -- events -------------------------------------------------------------------------------

    @property
    def loop(self) -> asyncio.AbstractEventLoop | None:
        """The loop events are delivered on (the daemon's, once a call ran). Code on another
        thread calls the engine on this loop (``telcontar.agent.client.EngineClient``)."""
        return self._loop

    async def on_loop[T](self, work: Coroutine[Any, Any, T]) -> T:
        """Await ``work`` on the engine's own loop, from another loop (a job thread's, a client's)."""
        loop = self._loop
        if loop is None or loop is asyncio.get_running_loop():
            return await work
        try:
            if loop.is_closed():
                raise RuntimeError("closed")
            future = asyncio.run_coroutine_threadsafe(work, loop)
        except RuntimeError:  # closed before the check, or between the check and the call
            work.close()
            raise TctError(ErrorCode.internal, "the engine's event loop is closed") from None
        return await asyncio.wrap_future(future)

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        """Deliver events on ``loop``. ``call`` and ``subscribe`` bind the running loop."""
        self._loop = loop

    def add_listener(self, listener: Listener) -> None:
        with self._state:
            self._listeners.append(listener)

    def remove_listener(self, listener: Listener) -> None:
        with self._state:
            if listener in self._listeners:
                self._listeners.remove(listener)

    def notify(self, type: str, kb: str | None, **data: Any) -> None:
        """Emit ``{type, kb, at, ...}`` to every subscriber."""
        self.emit({"type": type, "kb": kb, "at": now_iso(self.clock), **data})

    def emit(self, event: dict[str, Any]) -> None:
        """Deliver an event to the listeners on the event-loop thread. Safe from any thread."""
        loop = self._loop
        if loop is not None and not loop.is_closed():
            try:
                loop.call_soon_threadsafe(self._deliver, event)
                return
            except RuntimeError:  # the loop closed between the check and the call
                pass
        self._deliver(event)

    def _deliver(self, event: dict[str, Any]) -> None:
        with self._state:
            listeners = list(self._listeners)
        for listener in listeners:
            try:
                listener(event)
            except Exception:
                logger.exception("an event listener failed")

    # -- dispatch -----------------------------------------------------------------------------

    async def call(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        actor: str = "in-process",
    ) -> dict[str, Any]:
        """Run one command and return its JSON-ready result. Failures raise ``TctError``."""
        if self._closed:
            raise TctError(ErrorCode.internal, "the engine is closed")
        loop = asyncio.get_running_loop()
        self.bind_loop(loop)
        cmd = commands.get(method)
        if cmd is None:
            raise TctError(
                ErrorCode.not_supported,
                f"unknown method: {method}",
                "List the available methods with the client.",
            )
        raw = dict(params or {})
        kb_ref = raw.pop("kb", None) if cmd.needs_kb else None
        if kb_ref is not None and not isinstance(kb_ref, str):
            raise TctError(ErrorCode.invalid_argument, "`kb` must be a string")
        validated = _validate(cmd, raw)
        kb = self.resolve_kb(kb_ref) if cmd.needs_kb else None
        if kb is not None and not cmd.read_only and kb.read_only:
            raise TctError(
                ErrorCode.kb_read_only,
                f"the base at {kb.root} is open read-only",
                "Another process may hold it, or its files come from a newer version.",
            )
        context = CallContext(self, kb, actor)
        return await loop.run_in_executor(self._executor, self._invoke, cmd, context, validated)

    def _invoke(self, cmd: Command, context: CallContext, params: BaseModel) -> dict[str, Any]:
        lock: AbstractContextManager[Any] = nullcontext()
        if context.kb is not None and not cmd.read_only:
            lock = self.kb_lock(context.kb.kb_id)
        try:
            with lock:
                value = cmd.handler(context, params)
            return _dump(cmd, value)
        except TctError as exc:
            if exc.code == ErrorCode.internal:
                logger.exception("command %s failed", cmd.name)
            raise
        except Exception as exc:
            logger.exception("command %s failed", cmd.name)
            if context.kb is not None and (named := refusal(context.kb.root, exc)) is not None:
                raise named from exc
            raise TctError(
                ErrorCode.internal,
                f"{type(exc).__name__} in {cmd.name}",
                INTERNAL_HINT,
            ) from exc

    async def aclose(self, *, interrupt: bool = False) -> None:
        """Stop jobs (cancel them, or interrupt them so they resume), stop the workers, close bases."""
        if self._closed:
            return
        self._closed = True
        await asyncio.to_thread(partial(self.jobs.shutdown, 5.0, interrupt=interrupt))
        await asyncio.to_thread(self._executor.shutdown, wait=True, cancel_futures=True)
        for handle in self.open_kbs():
            try:
                handle.close()
            except Exception:
                logger.exception("closing base %s failed", handle.kb_id)
        with self._state:
            self._kbs.clear()
            self._listeners.clear()
        self._loop = None


def _stamp(path: Path) -> tuple[int, int] | None:
    try:
        found = path.stat()
    except OSError:
        return None
    return found.st_mtime_ns, found.st_size


def _path_key(path: Path) -> str:
    """Compare roots the same way on both sides: ``..`` folded, links followed, case per OS."""
    return os.path.normcase(os.path.realpath(path))


def _validate(cmd: Command, raw: dict[str, Any]) -> BaseModel:
    try:
        return cmd.params.model_validate(raw)
    except ValidationError as exc:
        problems = [
            {"path": ".".join(str(part) for part in err["loc"]), "message": err["msg"]}
            for err in exc.errors(include_url=False, include_input=False, include_context=False)
        ]
        summary = "; ".join(f"{p['path'] or 'params'}: {p['message']}" for p in problems)
        raise TctError(
            ErrorCode.invalid_argument,
            f"invalid arguments for {cmd.name}: {summary}",
            data={"errors": problems},
        ) from exc


def _dump(cmd: Command, value: Any) -> dict[str, Any]:
    try:
        if isinstance(value, cmd.result):
            model = value
        else:
            model = cmd.result.model_validate({} if value is None else value)
        return model.model_dump(mode="json")
    except (ValidationError, PydanticSerializationError) as exc:
        raise TctError(
            ErrorCode.internal,
            f"the result of {cmd.name} does not match its schema",
            "This is a bug in telcontar.",
        ) from exc
