"""Helpers for history tests: a ready ``History``, raw event lines, and month files built by hand."""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from telcontar.core.repository.history import History
from telcontar.core.repository.layout import Layout
from tests.support.clock import FakeClock
from tests.support.repository import counter_ids

BY = "tct/test"


def make_history(
    root: Path,
    *,
    clock: FakeClock | None = None,
    read_only: bool = False,
) -> tuple[History, Layout, FakeClock]:
    """A history over ``root/.tct/journal`` (nothing is created until the first append)."""
    layout = Layout(root)
    fake = clock or FakeClock()
    history = History(layout, clock=fake, new_id=counter_ids().new, by=BY, read_only=read_only)
    return history, layout, fake


def ulid(number: int) -> str:
    """A valid event id that sorts by ``number`` (1..999999)."""
    return f"01JD{number:06d}" + "0" * 16


def event_line(
    number: int,
    at: str = "2026-12-05T09:00:00.000Z",
    kind: str = "scan",
    *,
    v: Any = 1,
    actor: str = "cli",
    summary: str = "",
    data: dict[str, Any] | None = None,
    **extra: Any,
) -> str:
    """The text of one history line (without its newline); ``extra`` adds unknown fields."""
    body: dict[str, Any] = {
        "v": v,
        "id": ulid(number),
        "at": at,
        "by": BY,
        "actor": actor,
        "kind": kind,
        "data": data if data is not None else {},
        "summary": summary,
        **extra,
    }
    return json.dumps(body, ensure_ascii=False, separators=(",", ":"))


def month_path(layout: Layout, month: str, suffix: str = "") -> Path:
    return layout.journal / f"history-{month}{suffix}.jsonl"


def write_month(
    layout: Layout,
    month: str,
    lines: Sequence[str],
    *,
    suffix: str = "",
    trailing_newline: bool = True,
) -> Path:
    """Write a month file (or, with ``suffix``, a conflict copy of it) from raw lines."""
    path = month_path(layout, month, suffix)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = "\n".join(lines) + ("\n" if trailing_newline and lines else "")
    path.write_bytes(text.encode("utf-8"))
    return path


def ids(history: History, **query: Any) -> list[str]:
    """The ids of every event a query returns (one page of up to 500)."""
    return [event.id for event in history.query(limit=500, **query).events]
