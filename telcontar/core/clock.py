"""Time: UTC only, ISO 8601, millisecond precision, ``Z`` suffix.

Every ``at`` value in records, history and events goes through here. Millisecond precision
matters: "last write wins on ``at``" in a sync-conflict merge would tie too often with seconds.
A clock is any callable that returns an aware ``datetime``; tests inject a fake one.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

from telcontar.core.errors import ErrorCode, TctError

Clock = Callable[[], datetime]


def utc_now() -> datetime:
    """The system clock, in UTC. The default ``Clock``."""
    return datetime.now(UTC)


def to_iso(moment: datetime) -> str:
    """Format an aware datetime as ``YYYY-MM-DDTHH:MM:SS.mmmZ`` (converted to UTC)."""
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise TctError(ErrorCode.invalid_argument, "a naive datetime has no time zone")
    stamp = moment.astimezone(UTC).isoformat(timespec="milliseconds")
    return stamp.removesuffix("+00:00") + "Z"


def now_iso(clock: Clock = utc_now) -> str:
    """The current time of ``clock`` as an ISO string."""
    return to_iso(clock())


def parse_iso(text: str) -> datetime:
    """Parse an ISO 8601 timestamp (``Z`` or an offset; second precision is accepted) into UTC."""
    try:
        moment = datetime.fromisoformat(text)
    except ValueError as exc:
        raise TctError(
            ErrorCode.invalid_argument,
            f"not an ISO 8601 timestamp: {text!r}",
            "Use a form like 2026-12-05T09:00:00Z.",
        ) from exc
    if moment.tzinfo is None:
        raise TctError(
            ErrorCode.invalid_argument,
            f"timestamp has no time zone: {text!r}",
            "End the timestamp with Z, or give an offset such as +01:00.",
        )
    return moment.astimezone(UTC)
