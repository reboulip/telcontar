"""The command registry: one declared function per ``<object>.<verb>`` method.

A command declares Pydantic ``params`` and ``result`` models (they become the MCP input and
output schemas in Phase 31), whether it is ``read_only`` (drives ``readOnlyHint`` and the
"resend once after a lost connection" rule), whether it is ``task_capable`` (long commands
that return a ``job_id``), and whether it ``needs_kb`` (the engine resolves the base and
strips the ``kb`` argument before validation).

Every module in this package is imported by ``discover()``. A later item adds a command by
adding a module here (``kb.py``, ``history.py``, ``scan.py`` ...); it never edits this file.
"""

from __future__ import annotations

import importlib
import pkgutil
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field

from telcontar.core.context import CallContext

Handler = Callable[[CallContext, Any], Any]
T = TypeVar("T")


@dataclass(frozen=True)
class Command:
    name: str
    handler: Handler
    params: type[BaseModel]
    result: type[BaseModel]
    read_only: bool
    task_capable: bool = False
    needs_kb: bool = True

    @property
    def summary(self) -> str:
        doc = (self.handler.__doc__ or "").strip()
        return doc.splitlines()[0] if doc else ""


_REGISTRY: dict[str, Command] = {}


def register(cmd: Command) -> None:
    """Add a command. A different handler under an existing name is a programming error."""
    existing = _REGISTRY.get(cmd.name)
    if existing is not None and _identity(existing.handler) != _identity(cmd.handler):
        raise ValueError(f"command {cmd.name!r} is already registered")
    _REGISTRY[cmd.name] = cmd


def unregister(name: str) -> None:
    """Remove a command (tests that register their own commands clean up with this)."""
    _REGISTRY.pop(name, None)


def get(name: str) -> Command | None:
    return _REGISTRY.get(name)


def all_commands() -> dict[str, Command]:
    return dict(_REGISTRY)


def command(
    name: str,
    *,
    params: type[BaseModel],
    result: type[BaseModel],
    read_only: bool,
    task_capable: bool = False,
    needs_kb: bool = True,
) -> Callable[[Handler], Handler]:
    """Register the decorated function as the handler of ``name``."""

    def decorator(handler: Handler) -> Handler:
        register(Command(name, handler, params, result, read_only, task_capable, needs_kb))
        return handler

    return decorator


def discover() -> list[str]:
    """Import every module of this package so that its commands register. Idempotent."""
    names = []
    for module in pkgutil.iter_modules(__path__):
        importlib.import_module(f"{__name__}.{module.name}")
        names.append(module.name)
    return sorted(names)


def _identity(handler: Handler) -> tuple[str, str]:
    return (getattr(handler, "__module__", ""), getattr(handler, "__qualname__", repr(handler)))


class NoParams(BaseModel):
    """Params of a command that takes none."""

    model_config = ConfigDict(extra="forbid")


class PageParams(BaseModel):
    """Pagination arguments shared by every listing command."""

    model_config = ConfigDict(extra="forbid")

    cursor: str | None = None
    limit: int = Field(default=50, ge=1, le=500)


class Page(BaseModel, Generic[T]):
    """A page of a listing: ``next_cursor`` is null on the last page."""

    items: list[T]
    next_cursor: str | None = None
