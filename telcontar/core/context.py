"""What a command handler receives: the call context and the open-base handle contract."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

if TYPE_CHECKING:
    from telcontar.core.engine import Engine
    from telcontar.core.home import TctHome
    from telcontar.core.jobs import JobRunner
    from telcontar.core.userconfig import UserConfig


class KbHandle(Protocol):
    """An open knowledge base, as the engine sees it. Phase 29's ``KnowledgeBase`` satisfies it."""

    @property
    def kb_id(self) -> str: ...

    @property
    def root(self) -> Path: ...

    @property
    def read_only(self) -> bool: ...

    def close(self) -> None: ...


@dataclass(frozen=True)
class CallContext:
    """One call: the engine, the resolved base (if the command needs one) and who is calling.

    ``actor`` is ``cli``, ``mcp:<client>``, ``in-process`` or ``system``; history records it.
    """

    engine: Engine
    kb: KbHandle | None
    actor: str

    @property
    def home(self) -> TctHome:
        return self.engine.home

    @property
    def config(self) -> UserConfig:
        return self.engine.config

    @property
    def jobs(self) -> JobRunner:
        return self.engine.jobs

    def now(self) -> datetime:
        return self.engine.clock()

    def write_lock(self) -> AbstractContextManager[Any]:
        """The write lock of the resolved base (a no-op without one)."""
        return self.engine.kb_lock(self.kb.kb_id if self.kb else None)

    def notify(self, type: str, **data: Any) -> None:
        """Emit an event for subscribers, tagged with the resolved base."""
        self.engine.notify(type, self.kb.kb_id if self.kb else None, **data)


Listener = Callable[[dict[str, Any]], None]
