"""What a command handler receives: the call context and the open-base handle contract."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from telcontar.core.errors import ErrorCode, TctError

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


USER_ACTORS = frozenset({"cli", "app", "in-process"})
"""Actors that stand for a person at the keyboard. The facade of an AI runtime always names its
actor ``mcp:<client>``, so a model cannot pass for one of these. A command that only a person may
run (undo, restore, purge) checks ``CallContext.human``."""

EMBEDDED_JOB_CLIENT = "tct-embedded-job"
"""MCP client name of the embedded runtime's headless runs (bulk analysis, ventilation): no user
watches them, so they never relay the user's word (``person_or_chat`` refuses them)."""
EMBEDDED_CHAT_CLIENT = "tct-embedded-chat"
"""MCP client name of the embedded runtime's dialogue in the app: a user is in the chat."""
HEADLESS_CLIENTS = frozenset({EMBEDDED_JOB_CLIENT})
EMBEDDED_ACTORS = frozenset({f"mcp:{EMBEDDED_JOB_CLIENT}", f"mcp:{EMBEDDED_CHAT_CLIENT}"})
"""The embedded runtime (``telcontar.agent``): an AI client like any other, logged apart in egress."""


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

    @property
    def human(self) -> bool:
        return self.actor in USER_ACTORS

    def require_user(self, what: str) -> None:
        """Refuse an actor that is not a person (defence in depth: the AI facade has no such tool)."""
        if not self.human:
            raise TctError(
                ErrorCode.approval_required,
                f"{what} is for the user: it is not available to {self.actor}",
                "Ask the user to run it in a terminal (tct) or in the app.",
                {"actor": self.actor},
            )

    def require_user_or_form(self, what: str, via: str | None) -> str:
        """For a write that raises trust (a human value, a validation): a person may do it, and so
        may the MCP facade after the user answered a form (``via="elicitation"``) or acted in a
        view (``via="view"``, checked by ``view.act``). No tool input carries either. Returns who
        answered: ``user``, ``elicitation`` or ``view``."""
        if self.human:
            return "user"
        if self.actor.startswith("mcp:") and via in ("elicitation", "view"):
            return str(via)
        raise TctError(
            ErrorCode.approval_required,
            f"{what} raises trust: only the user can do it, not {self.actor}",
            "Ask the user to confirm in the form, or to do it in `tct` or the app.",
            {"actor": self.actor, "reason": "person_needed"},
        )

    def person_or_chat(self, what: str, via: str | None) -> str:
        """For a human value the user may give in the chat (Gate G4, AL10): a person, a form or a
        view as in ``require_user_or_form``, and also an MCP runtime relaying what the user just
        said, which is recorded as ``chat``. A headless run has no user to relay, so it is refused,
        as is any other actor. Returns ``user``, ``elicitation``, ``view`` or ``chat``."""
        if self.human:
            return "user"
        client = self.actor.removeprefix("mcp:")
        if self.actor.startswith("mcp:") and client not in HEADLESS_CLIENTS:
            return str(via) if via in ("elicitation", "view") else "chat"
        raise TctError(
            ErrorCode.approval_required,
            f"{what} raises trust: only the user can do it, not {self.actor}",
            "Ask the user, in the chat or in `tct` or the app.",
            {"actor": self.actor, "reason": "person_needed"},
        )

    def now(self) -> datetime:
        return self.engine.clock()

    def write_lock(self) -> AbstractContextManager[Any]:
        """The write lock of the resolved base (a no-op without one)."""
        return self.engine.kb_lock(self.kb.kb_id if self.kb else None)

    def notify(self, type: str, **data: Any) -> None:
        """Emit an event for subscribers, tagged with the resolved base."""
        self.engine.notify(type, self.kb.kb_id if self.kb else None, **data)


Listener = Callable[[dict[str, Any]], None]
