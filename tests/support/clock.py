"""A fake clock for tests: a callable that returns a fixed, advanceable UTC datetime."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta


class FakeClock:
    """``Clock`` that stays put until ``advance`` moves it."""

    def __init__(self, start: datetime | None = None) -> None:
        self.now = start or datetime(2026, 12, 5, 9, 0, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **delta: float) -> None:
        self.now += timedelta(**delta)
