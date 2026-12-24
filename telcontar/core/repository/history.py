"""The history of a base: what happened to it, one JSONL file per UTC month.

``.tct/journal/history-YYYY-MM.jsonl`` holds one event per line (``init``, ``scan``, ``records``,
``migration``, ``repair``; other kinds are allowed and read back unchanged). It is the user-facing
log behind ``kb.log`` (and later ``tct log`` and ``tct://kb/log``). It travels with the folder, so
colleagues share it.

Line format, fixed key order, compact separators, UTF-8, ``\\n``::

    {"v":1,"id":"<ULID>","at":"<UTC ISO, ms>","by":"tct/<version>","actor":"cli",
     "kind":"scan","data":{...},"summary":"..."}

Writing: one ``write()``, a flush and an ``os.fsync`` per event, so an event that was reported as
recorded survives a crash. The file is only ever appended to: history is never rewritten, repaired
or compacted. A torn last line (a crash in the middle of a write) stays where it is; the next
append starts on a new line. The directory entry of a brand-new month file is not fsynced.

Reading never writes. Lines that cannot be decoded, lines of a newer format (``v`` above 1) and
lines without a usable ``id``, ``at`` or ``kind`` are skipped. Events are ordered by ``(at, id)``,
with ``at`` compared as a time (a foreign writer may use second precision). A month file and its
sync-conflict copies (``history-2026-12 (conflicted copy).jsonl``) are read as a union by event id.
Across colleagues the order is only as good as their clocks.

A writable open calls ``merge_conflict_copies``: the events of a copy that the canonical file
lacks are appended to it, and the copy is moved to ``.tct/bin/<batch>/`` with a manifest. A copy
that holds lines of a newer format is left alone. Nothing here deletes a file.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import re
import threading
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Any, Literal, TypeVar

from telcontar.core.clock import Clock, parse_iso, to_iso
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.ids import is_ulid
from telcontar.core.repository import bin as trash
from telcontar.core.repository import jsonl
from telcontar.core.repository.jsonl import find_conflict_copies, valid_record_id
from telcontar.core.repository.layout import Layout

logger = logging.getLogger(__name__)

HISTORY_VERSION = 1
KIND_RE = re.compile(r"^[a-z][a-z0-9_.]*$")
KIND_INIT = "init"
KIND_SCAN = "scan"
KIND_RECORDS = "records"
KIND_MIGRATION = "migration"
KIND_REPAIR = "repair"
KNOWN_KINDS = (KIND_INIT, KIND_SCAN, KIND_RECORDS, KIND_MIGRATION, KIND_REPAIR)

DEFAULT_LIMIT = 50
MAX_LIMIT = 500

Order = Literal["asc", "desc"]
_T = TypeVar("_T")
_Key = tuple[datetime, str]
_MONTH_FILE = re.compile(r"^history-(\d{4}-\d{2})(.*)\.jsonl$")
_DATE_ONLY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_COPY_SEPARATORS = " -._("


@dataclass(frozen=True)
class HistoryEvent:
    """One line of the history."""

    v: int
    id: str
    at: str
    by: str
    actor: str
    kind: str
    data: dict[str, Any]
    summary: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "v": self.v,
            "id": self.id,
            "at": self.at,
            "by": self.by,
            "actor": self.actor,
            "kind": self.kind,
            "data": self.data,
            "summary": self.summary,
        }


@dataclass(frozen=True)
class HistoryPage:
    """A page of events. ``next_cursor`` is ``None`` on the last page."""

    events: tuple[HistoryEvent, ...]
    next_cursor: str | None


@dataclass(frozen=True)
class HistoryMerge:
    """What ``merge_conflict_copies`` did. Names are relative to ``.tct/``."""

    merged: tuple[str, ...] = ()
    unmerged: tuple[str, ...] = ()

    def is_empty(self) -> bool:
        return not (self.merged or self.unmerged)


@dataclass(frozen=True)
class _Entry:
    key: _Key
    event: HistoryEvent
    raw: str


@dataclass
class _FileRead:
    entries: list[_Entry]
    newer: bool = False


# -- names and cursors ----------------------------------------------------------------------------


def month_file_name(at: str) -> str:
    """``history-2026-12.jsonl`` for an ``at`` in December 2026 (the month is the UTC date)."""
    return f"history-{at[:7]}.jsonl"


def encode_cursor(at: str, event_id: str) -> str:
    """An opaque page cursor: base64url (no padding) of ``at|id`` of the last event of a page."""
    return base64.urlsafe_b64encode(f"{at}|{event_id}".encode()).decode("ascii").rstrip("=")


def decode_cursor(text: str) -> tuple[str, str]:
    """The ``(at, id)`` inside a cursor. Raise ``invalid_argument`` for anything else."""
    try:
        padded = (text + "=" * (-len(text) % 4)).encode("ascii")
        raw = base64.b64decode(padded, altchars=b"-_", validate=True).decode("utf-8")
        at, separator, event_id = raw.partition("|")
        if not separator or not valid_record_id(event_id):
            raise ValueError("no event id")
        parse_iso(at)
    except (ValueError, TctError) as exc:  # binascii.Error and UnicodeError are ValueErrors
        raise TctError(
            ErrorCode.invalid_argument,
            "not a valid cursor",
            "Pass the `next_cursor` of a previous page, unchanged.",
        ) from exc
    return at, event_id


def _check_kind(kind: str) -> str:
    if not isinstance(kind, str) or KIND_RE.fullmatch(kind) is None:
        raise TctError(
            ErrorCode.invalid_argument,
            f"not a valid event kind: {kind!r}",
            "A kind starts with a lower-case letter, then lower-case letters, digits, _ or .",
        )
    return kind


def _check_kinds(kinds: Iterable[str] | None) -> frozenset[str] | None:
    if kinds is None:
        return None
    checked = frozenset(_check_kind(kind) for kind in kinds)
    return checked or None


# -- reading a file -------------------------------------------------------------------------------


def _parse(raw: object) -> HistoryEvent | None:
    """An event from a decoded JSON value, or ``None`` if it is not a usable version-1 event."""
    if not isinstance(raw, dict):
        return None
    version = raw.get("v")
    if type(version) is not int or version != HISTORY_VERSION:
        return None
    event_id, at, kind = raw.get("id"), raw.get("at"), raw.get("kind")
    if not valid_record_id(event_id) or not isinstance(at, str) or not isinstance(kind, str):
        return None
    if not kind:
        return None
    try:
        parse_iso(at)
    except TctError:
        return None
    data = raw.get("data")
    return HistoryEvent(
        v=version,
        id=str(event_id),
        at=at,
        by=_text(raw.get("by")),
        actor=_text(raw.get("actor")),
        kind=kind,
        data=data if isinstance(data, dict) else {},
        summary=_text(raw.get("summary")),
    )


def _text(value: object) -> str:
    return value if isinstance(value, str) else ""


def _key(event: HistoryEvent) -> _Key:
    return (parse_iso(event.at), event.id)


def _is_newer(raw: object) -> bool:
    if not isinstance(raw, dict):
        return False
    version = raw.get("v")
    return type(version) is int and version > HISTORY_VERSION


def _retry(action: Callable[[], _T]) -> _T:
    """Run ``action``, waiting and retrying on a Windows sharing violation."""
    for delay in jsonl.RETRY_DELAYS:
        try:
            return action()
        except PermissionError:
            threading.Event().wait(delay)
    return action()


def _read_file(path: Path, holding: bytes = b"") -> _FileRead:
    """Every usable event of one file, in file order. Never writes. Lines without ``holding`` are
    left out before they are parsed: the caller still checks what it asked for."""
    try:
        content = _retry(path.read_bytes)
    except FileNotFoundError:
        return _FileRead([])
    result = _FileRead([])
    for piece in content.split(b"\n"):
        if holding not in piece or not piece.strip():
            continue
        try:
            text = piece.decode("utf-8").strip()
            raw = json.loads(text)
        except ValueError:  # includes UnicodeDecodeError
            continue
        if _is_newer(raw):
            result.newer = True
            continue
        event = _parse(raw)
        if event is not None:
            result.entries.append(_Entry(_key(event), event, text))
    return result


def _month_of(moment: datetime) -> str:
    return f"{moment.year:04d}-{moment.month:02d}"


def _date_start(text: str) -> datetime | None:
    """Midnight UTC of a ``YYYY-MM-DD`` string; ``None`` if the text is not date-only."""
    if _DATE_ONLY.fullmatch(text) is None:
        return None
    try:
        return datetime.combine(date.fromisoformat(text), time.min, tzinfo=UTC)
    except ValueError as exc:
        raise TctError(
            ErrorCode.invalid_argument,
            f"not a calendar date: {text!r}",
            "Use a form like 2026-12-05.",
        ) from exc


# -- the history ----------------------------------------------------------------------------------


class History:
    """The history of one base. Thread-safe within a process; ``read_only`` refuses ``append``."""

    def __init__(
        self,
        layout: Layout,
        *,
        clock: Clock,
        new_id: Callable[[], str],
        by: str,
        read_only: bool,
    ) -> None:
        self._layout = layout
        self._clock = clock
        self._new_id = new_id
        self._by = by
        self._read_only = read_only
        self._lock = threading.RLock()

    @property
    def read_only(self) -> bool:
        return self._read_only

    # -- writing ------------------------------------------------------------------------------

    def append(
        self,
        kind: str,
        *,
        actor: str,
        summary: str,
        data: dict[str, Any] | None = None,
    ) -> HistoryEvent:
        """Record one event: one write, a flush and an fsync. Returns the event as stored."""
        self._require_writable()
        _check_kind(kind)
        if not isinstance(actor, str) or not actor:
            raise TctError(ErrorCode.invalid_argument, "an event needs an actor")
        if not isinstance(summary, str):
            raise TctError(ErrorCode.invalid_argument, "an event summary is a string")
        with self._lock:
            at = to_iso(self._clock())
            body = {
                "v": HISTORY_VERSION,
                "id": self._new_id(),
                "at": at,
                "by": self._by,
                "actor": actor,
                "kind": kind,
                "data": {} if data is None else data,
                "summary": summary,
            }
            try:
                text = json.dumps(body, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
                text.encode("utf-8")
            except (TypeError, ValueError) as exc:  # includes UnicodeEncodeError
                raise TctError(
                    ErrorCode.invalid_argument,
                    "the event data cannot be written as JSON",
                    "Use only strings, numbers, booleans, lists and objects.",
                ) from exc
            event = _parse(json.loads(text))
            if event is None:
                raise TctError(ErrorCode.internal, "the event was not valid and was not written")
            self._write_lines(self._layout.journal / month_file_name(at), [text])
            return event

    def merge_conflict_copies(self) -> HistoryMerge:
        """Fold sync-conflict copies of month files into their canonical files (writable only).

        Events the canonical file lacks are appended to it (original text, one write and fsync per
        month). Each copy then goes to ``.tct/bin/<batch>/`` with a manifest. A copy with lines of a
        newer format stays in place and is reported as unmerged. Running it twice changes nothing.
        """
        self._require_writable()
        with self._lock:
            merged: list[str] = []
            unmerged: list[str] = []
            batch: Path | None = None
            entries: list[dict[str, Any]] = []
            for canonical, copies in self._groups().values():
                if not copies:
                    continue
                reads = {copy: _read_file(copy) for copy in copies}
                mergeable = [copy for copy in copies if not reads[copy].newer]
                unmerged += [self._name(copy) for copy in copies if reads[copy].newer]
                if not mergeable:
                    continue
                known = {entry.event.id for entry in _read_file(canonical).entries}
                fresh: list[_Entry] = []
                for copy in mergeable:
                    for entry in reads[copy].entries:
                        if entry.event.id not in known:
                            known.add(entry.event.id)
                            fresh.append(entry)
                done: list[Path] = []
                try:
                    if fresh:
                        fresh.sort(key=lambda entry: entry.key)
                        self._write_lines(canonical, [entry.raw for entry in fresh])
                    if batch is None:
                        batch = trash.new_batch(self._layout, self._new_id)
                    for copy in mergeable:
                        rel = copy.relative_to(self._layout.root).as_posix()
                        stored = trash.set_aside(batch, copy, rel, move=True)
                        entries.append(
                            {
                                "original": rel,
                                "content_id": None,
                                "stored": stored.relative_to(batch).as_posix(),
                                "why": "sync-conflict",
                            }
                        )
                        done.append(copy)
                except OSError:
                    logger.warning("could not merge history copies of %s", canonical, exc_info=True)
                merged += [self._name(copy) for copy in done]
                unmerged += [self._name(copy) for copy in mergeable if copy not in done]
            if batch is not None and entries:
                try:
                    trash.write_manifest(
                        batch,
                        reason="sync-conflict",
                        at=to_iso(self._clock()),
                        entries=entries,
                    )
                except OSError:
                    logger.warning("could not write the manifest of %s", batch, exc_info=True)
            return HistoryMerge(tuple(merged), tuple(unmerged))

    # -- reading ------------------------------------------------------------------------------

    def query(
        self,
        *,
        since: str | None = None,
        until: str | None = None,
        kinds: Iterable[str] | None = None,
        limit: int = DEFAULT_LIMIT,
        cursor: str | None = None,
        order: Order = "desc",
    ) -> HistoryPage:
        """A page of events, newest first by default, ordered by ``(at, id)``.

        ``since``: a date (``2026-12-05``, from midnight UTC, inclusive), a date-time with a time
        zone (inclusive) or a full event id (the events after that one, it excluded). ``until``: a
        date (that whole day is included) or a date-time with a time zone (inclusive). ``kinds``
        keeps only those kinds (empty or ``None`` keeps all). ``limit`` is clamped to 1..500.
        ``cursor`` is the ``next_cursor`` of the previous page, used with the same filters.
        """
        if order not in ("asc", "desc"):
            raise TctError(ErrorCode.invalid_argument, "order is 'asc' or 'desc'")
        limit = max(1, min(MAX_LIMIT, int(limit)))
        wanted = _check_kinds(kinds)
        with self._lock:
            groups = self._groups()
            lower = None if since is None else self._since_key(since, groups)
            upper = None if until is None else _until_key(until)
            if cursor is not None:
                at, event_id = decode_cursor(cursor)
                position = (parse_iso(at), event_id)
                if order == "asc":
                    lower = position if lower is None else max(lower, position)
                else:
                    upper = position if upper is None else min(upper, position)
            months = sorted(groups)
            if lower is not None:
                months = [m for m in months if m >= _month_of(lower[0])]
            if upper is not None:
                months = [m for m in months if m <= _month_of(upper[0])]
            if order == "desc":
                months.reverse()
            chosen: list[_Entry] = []
            for month in months:
                found = self._load(groups[month])
                found = [
                    entry
                    for entry in found
                    if (lower is None or entry.key > lower)
                    and (upper is None or entry.key < upper)
                    and (wanted is None or entry.event.kind in wanted)
                ]
                if order == "desc":
                    found.reverse()
                chosen += found
                if len(chosen) > limit:
                    break
        page = chosen[:limit]
        more = len(chosen) > limit
        next_cursor = encode_cursor(page[-1].event.at, page[-1].event.id) if more else None
        return HistoryPage(tuple(entry.event for entry in page), next_cursor)

    def find(self, event_id: str) -> HistoryEvent | None:
        """The event with this id (upper or lower case), or ``None``."""
        wanted = event_id.strip().upper()
        with self._lock:
            groups = self._groups()
            for month in sorted(groups, reverse=True):
                for entry in self._load(groups[month]):
                    if entry.event.id == wanted:
                        return entry.event
        return None

    def last(self, kind: str | None = None) -> HistoryEvent | None:
        """The newest event (of ``kind``, if given), or ``None``."""
        if kind is not None:
            _check_kind(kind)
        with self._lock:
            groups = self._groups()
            for month in sorted(groups, reverse=True):
                # every reading of a document asks for the last scan: do not parse the whole month
                found = self._load(groups[month], b"" if kind is None else f'"{kind}"'.encode())
                if kind is not None:
                    found = [entry for entry in found if entry.event.kind == kind]
                if found:
                    return found[-1].event
        return None

    # -- internals ----------------------------------------------------------------------------

    def _require_writable(self) -> None:
        if self._read_only:
            raise TctError(
                ErrorCode.kb_read_only,
                "the base is open read-only",
                "Another process may hold it, or its files come from a newer version.",
            )

    def _name(self, path: Path) -> str:
        return path.relative_to(self._layout.tct).as_posix()

    def _groups(self) -> dict[str, tuple[Path, list[Path]]]:
        """``{month: (canonical file, conflict copies)}`` for every month with a file."""
        try:
            names = os.listdir(self._layout.journal)
        except OSError:
            return {}
        months: set[str] = set()
        for name in names:
            match = _MONTH_FILE.match(name)
            if match is None:
                continue
            rest = match.group(2)
            if rest == "" or rest[0] in _COPY_SEPARATORS:
                months.add(match.group(1))
        groups = {}
        for month in months:
            canonical = self._layout.journal / f"history-{month}.jsonl"
            groups[month] = (canonical, find_conflict_copies(canonical))
        return groups

    @staticmethod
    def _load(group: tuple[Path, list[Path]], holding: bytes = b"") -> list[_Entry]:
        """The union of a month file and its copies by event id (canonical first), sorted."""
        canonical, copies = group
        union: dict[str, _Entry] = {}
        for path in (canonical, *copies):
            for entry in _read_file(path, holding).entries:
                union.setdefault(entry.event.id, entry)
        return sorted(union.values(), key=lambda entry: entry.key)

    def _since_key(self, since: str, groups: dict[str, tuple[Path, list[Path]]]) -> _Key:
        text = since.strip()
        if is_ulid(text.upper()):
            return self._anchor_key(text.upper(), groups)
        start = _date_start(text)
        if start is None:
            start = parse_iso(text)
        return (start, "")

    def _anchor_key(self, event_id: str, groups: dict[str, tuple[Path, list[Path]]]) -> _Key:
        for month in sorted(groups, reverse=True):
            for entry in self._load(groups[month]):
                if entry.event.id == event_id:
                    return entry.key
        raise TctError(
            ErrorCode.invalid_argument,
            f"no event has the id {event_id}",
            "Use the id of an event of this base, a date or a date-time with a time zone.",
        )

    def _write_lines(self, path: Path, lines: list[str]) -> None:
        """Append complete lines in one ``write()``, flush, ``fsync``. A torn tail gets a ``\\n``."""
        payload = "".join(f"{line}\n" for line in lines).encode("utf-8")
        path.parent.mkdir(parents=True, exist_ok=True)
        handle = _retry(lambda: path.open("a+b"))
        with handle:
            handle.seek(0, os.SEEK_END)
            size = handle.tell()
            if size:
                handle.seek(size - 1)
                if handle.read(1) != b"\n":
                    payload = b"\n" + payload
                handle.seek(0, os.SEEK_END)
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())


def _until_key(until: str) -> _Key | None:
    """The exclusive upper bound of an ``until`` value (``None``: no bound, the date is too far)."""
    text = until.strip()
    day = _date_start(text)
    try:
        if day is not None:
            return (day + timedelta(days=1), "")
        return (parse_iso(text) + timedelta(microseconds=1), "")
    except OverflowError:
        return None
