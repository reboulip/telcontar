"""Structured errors with stable codes.

Every failure that crosses a facade boundary (CLI, MCP, local app) is a ``TctError``: a stable
``code`` that clients can switch on, a human ``message``, an optional ``hint`` that says what to
do next, and optional JSON ``data``. Codes are additive: never rename or remove one.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any


class ErrorCode(StrEnum):
    """The stable error codes (``specs/mcp-surface.md`` plus the G0 and Phase 29 additions)."""

    kb_not_found = "kb_not_found"
    path_outside_base = "path_outside_base"
    profile_validation = "profile_validation"
    plan_not_approved = "plan_not_approved"
    approval_required = "approval_required"
    budget_exceeded = "budget_exceeded"
    egress_blocked = "egress_blocked"
    model_unavailable = "model_unavailable"
    job_running = "job_running"
    not_supported = "not_supported"
    plan_not_found = "plan_not_found"
    job_not_found = "job_not_found"
    plan_already_applied = "plan_already_applied"
    migration_required = "migration_required"
    invalid_argument = "invalid_argument"
    internal = "internal"
    kb_exists = "kb_exists"
    kb_invalid = "kb_invalid"
    kb_read_only = "kb_read_only"
    path_exists = "path_exists"
    config_invalid = "config_invalid"
    keyring_unavailable = "keyring_unavailable"
    daemon_unavailable = "daemon_unavailable"
    policy_locked = "policy_locked"
    update_failed = "update_failed"
    write_refused = "write_refused"


INTERNAL_HINT = "The log says what happened: `tct app`, Settings, Errors."
"""Never the path of the log: a hint goes to the model, and the path holds the user's name."""


class TctError(Exception):
    """A structured error. ``code`` is an ``ErrorCode``, or a plain string from a newer peer."""

    def __init__(
        self,
        code: ErrorCode | str,
        message: str,
        hint: str = "",
        data: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code: str = _coerce(code)
        self.message = message
        self.hint = hint
        self.data = data

    def __repr__(self) -> str:
        return f"TctError({self.code!r}, {self.message!r})"

    def to_dict(self) -> dict[str, Any]:
        """The wire shape ``{code, message, hint, data?}``."""
        wire: dict[str, Any] = {"code": str(self.code), "message": self.message, "hint": self.hint}
        if self.data is not None:
            wire["data"] = self.data
        return wire

    @classmethod
    def from_dict(cls, wire: dict[str, Any]) -> TctError:
        """Rebuild an error from its wire shape. An unknown code is kept as a plain string."""
        return cls(
            str(wire.get("code", ErrorCode.internal)),
            str(wire.get("message", "")),
            str(wire.get("hint", "")),
            wire.get("data"),
        )


def _coerce(code: ErrorCode | str) -> str:
    try:
        return ErrorCode(code)
    except ValueError:
        return str(code)
