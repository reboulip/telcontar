"""Helpers for scanner tests: small trees, a simulated crash, fakes for the file system and the
cloud, and snapshots that two runs can be compared with."""

from __future__ import annotations

import os
import threading
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import asynccontextmanager, contextmanager
from dataclasses import replace
from pathlib import Path
from typing import Any, BinaryIO

import pytest

from telcontar.core.client import InProcessClient
from telcontar.core.commands import scan as scan_command
from telcontar.core.engine import Engine
from telcontar.core.home import TctHome
from telcontar.core.jobs import JobHandler
from telcontar.core.repository.base import KnowledgeBase
from telcontar.core.source import FileSystemSource, SkippedPath, SourceItem, WalkReport
from telcontar.core.state.cloud import CloudPolicy, default_cloud_policy
from telcontar.core.state.jobstore import RoutingJobStore
from telcontar.core.state.scan import Hook, scan_handler
from tests.support.clock import FakeClock

LONG_AGO = 1_500_000_000  # mtime of every test file: far from "now", so nothing is racy
PRODUCT_HANDLER = scan_command.HANDLER_FACTORY  # what ``kb.scan`` uses unless a test replaces it


class Crash(BaseException):
    """Stands for a process kill: the job runner must leave the job ``running``."""


# -- trees --------------------------------------------------------------------------------------


def put(root: Path, rel: str, text: str = "", *, mtime: int = LONG_AGO) -> Path:
    """Write a file with an old mtime (so the racy rule does not apply to it)."""
    target = root / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(text.encode("utf-8"))
    os.utime(target, (mtime, mtime))
    return target


def build_tree(root: Path, count: int = 8) -> dict[str, str]:
    """``count`` text files of unique content in two folders. Return ``{rel: text}``."""
    root.mkdir(parents=True, exist_ok=True)
    files = {}
    for number in range(count):
        rel = f"{'docs' if number % 2 == 0 else 'notes'}/file-{number}.txt"
        files[rel] = f"content of file {number}"
        put(root, rel, files[rel])
    return files


def mutate_tree(root: Path) -> None:
    """Every kind of change, on a tree from ``build_tree(root, 8)``: a move, a rename, a modification,
    a deletion, a copy and a new file."""
    (root / "notes").mkdir(exist_ok=True)
    os.rename(root / "docs/file-0.txt", root / "notes/file-0.txt")  # move
    os.rename(root / "docs/file-2.txt", root / "docs/renamed-2.txt")  # rename
    put(root, "docs/file-4.txt", "content of file 4, revised", mtime=LONG_AGO + 100)  # modify
    (root / "docs/file-6.txt").unlink()  # delete (a test file)
    put(root, "docs/copy-of-1.txt", "content of file 1")  # copy of notes/file-1.txt
    put(root, "docs/brand-new.txt", "never seen before")  # add


# -- engine and client --------------------------------------------------------------------------


@asynccontextmanager
async def open_client(
    tct_home: Path, clock: FakeClock | None = None, *, durable: bool = True
) -> Any:
    """A client over a new engine. ``durable`` routes jobs to each base's ``state.db``."""
    engine = Engine(
        TctHome(tct_home),
        clock=clock or FakeClock(),
        job_store=RoutingJobStore() if durable else None,
    )
    async with InProcessClient(engine=engine) as client:
        yield client


async def start(client: InProcessClient, root: Path, profile: str | None = None) -> str:
    """``kb.init`` and open: return the base id."""
    params = {"path": str(root), **({"profile": profile} if profile else {})}
    created = await client.call("kb.init", params)
    await client.open_kb(root)
    return str(created["kb_id"])


def _scanner_without_prequalification(engine: Engine) -> JobHandler:
    return scan_handler(engine.resolve_kb, default_cloud_policy())


@contextmanager
def _unless_prequalifying(prequalify: bool) -> Iterator[None]:
    """Run the scanner without its L1 pre-qualification (as it was before AD7), unless
    ``prequalify`` is true or the test installed its own handler. The tests written before AD7
    rely on that; the tests of the pre-qualification ask for it."""
    if prequalify or scan_command.HANDLER_FACTORY is not PRODUCT_HANDLER:
        yield
        return
    scan_command.HANDLER_FACTORY = _scanner_without_prequalification
    try:
        yield
    finally:
        scan_command.HANDLER_FACTORY = PRODUCT_HANDLER


async def scan(
    client: InProcessClient, kb: str, timeout: float = 240, *, prequalify: bool = False
) -> dict[str, Any]:
    """Run one scan to its end and return the job status. By default the scan does not
    pre-qualify (see ``_unless_prequalifying``); pass ``prequalify=True`` for the product
    handler."""
    with _unless_prequalifying(prequalify):
        started = await client.call("kb.scan", {"kb": kb})
        return await client.job_wait(started["job_id"], timeout)


async def scan_result(
    client: InProcessClient, kb: str, timeout: float = 240, *, prequalify: bool = False
) -> dict[str, Any]:
    """Run one scan that must succeed and return its result."""
    status = await scan(client, kb, timeout, prequalify=prequalify)
    assert status["state"] == "succeeded", status["error"]
    result: dict[str, Any] = status["result"]
    return result


async def listing(client: InProcessClient, kb: str, **params: Any) -> list[dict[str, Any]]:
    """Every item of ``doc.list``, following the cursor."""
    items: list[dict[str, Any]] = []
    cursor = None
    while True:
        page = await client.call("doc.list", {"kb": kb, "cursor": cursor, "limit": 500, **params})
        items += page["items"]
        cursor = page["next_cursor"]
        if cursor is None:
            return items


def base_of(client: InProcessClient, kb: str) -> KnowledgeBase:
    handle = client.engine.resolve_kb(kb)
    assert isinstance(handle, KnowledgeBase)
    return handle


def by_path(items: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {item["path"]: item for item in items}


def state_counts(items: list[dict[str, Any]]) -> Counter[str]:
    return Counter(item["state"] for item in items)


# -- installing a scan handler ------------------------------------------------------------------


def install(monkeypatch: pytest.MonkeyPatch, **options: Any) -> None:
    """Make ``kb.scan`` register a ``scan_handler`` built with ``options`` (a crash hook, a fake
    source, a fake cloud policy, small batches...)."""

    def factory(engine: Engine) -> JobHandler:
        cloud = options.get("cloud") or RecordingCloud()
        rest = {key: value for key, value in options.items() if key != "cloud"}
        return scan_handler(engine.resolve_kb, cloud, **rest)

    monkeypatch.setattr(scan_command, "HANDLER_FACTORY", factory)


class CrashAt:
    """A hook that raises ``Crash`` the first time the scanner reaches ``point``."""

    def __init__(self, point: str) -> None:
        self.point = point
        self.fired = threading.Event()

    def __call__(self, name: str) -> None:
        if name == self.point and not self.fired.is_set():
            self.fired.set()
            raise Crash(name)


def recording_hook() -> tuple[Hook, list[str]]:
    """A hook that only records the points the scanner reaches, in order."""
    points: list[str] = []
    return points.append, points


# -- fakes --------------------------------------------------------------------------------------


class RecordingCloud(CloudPolicy):
    """A cloud policy that records what it was asked to release, and can fail on chosen files."""

    def __init__(self, fail: tuple[str, ...] = ()) -> None:
        self.released: list[Path] = []
        self.fail = fail

    def release(self, path: Path) -> None:
        if path.name in self.fail:
            raise PermissionError(13, "access denied")
        self.released.append(path)


class FakeSource(FileSystemSource):
    """The real file system with some files shown as cloud-only, some unreadable, and every
    open and stat recorded."""

    def __init__(
        self,
        root: Path,
        *,
        offline: tuple[str, ...] = (),
        unreadable: tuple[str, ...] = (),
        changed_after_open: tuple[str, ...] = (),
        hide_dir: str | None = None,
    ) -> None:
        super().__init__(root)
        self.offline = set(offline)
        self.unreadable = set(unreadable)
        self.changed_after_open = set(changed_after_open)
        self.hide_dir = hide_dir
        self.opened: list[str] = []
        self._opened_set: set[str] = set()

    def walk(self, ignored: Any) -> WalkReport:
        report = super().walk(ignored)
        items = tuple(
            replace(item, offline=True) if item.rel in self.offline else item
            for item in report.items
            if self.hide_dir is None or not item.rel.startswith(self.hide_dir + "/")
        )
        skipped = report.skipped
        if self.hide_dir is not None:
            skipped = (*skipped, SkippedPath(self.hide_dir, "unreadable"))
        return replace(report, items=items, skipped=skipped)

    def open(self, rel: str) -> BinaryIO:
        self.opened.append(rel)
        self._opened_set.add(rel)
        if rel in self.unreadable:
            raise PermissionError(13, "Permission denied")
        return super().open(rel)

    def stat(self, rel: str) -> SourceItem:
        item = super().stat(rel)
        if rel in self.changed_after_open and rel in self._opened_set:
            return replace(item, mtime_ns=item.mtime_ns + 5_000_000_000)
        return item


def source_factory(**options: Any) -> Callable[[KnowledgeBase], FakeSource]:
    """A ``source`` option for ``install`` that remembers the source it made."""
    made: list[FakeSource] = []

    def factory(kb: KnowledgeBase) -> FakeSource:
        fake = FakeSource(kb.root, **options)
        made.append(fake)
        return fake

    factory.made = made  # type: ignore[attr-defined]
    return factory


# -- comparing two runs ---------------------------------------------------------------------------


def scan_ids(kb: KnowledgeBase) -> list[str]:
    """The ids of the completed scans, oldest first (from the ``scan`` events)."""
    page = kb.history.query(kinds=["scan"], order="asc", limit=500)
    return [str(event.data["scan_id"]) for event in page.events]


def normalized_projection(kb: KnowledgeBase) -> dict[str, list[tuple[Any, ...]]]:
    """``dump_projection()`` without the parts that differ between two bases that did the same
    thing: document ids and shards go, scan ids become ``scan0``, ``scan1``..."""
    dump = kb.state.dump_projection()
    paths = {row["doc_id"]: row["path"] for row in dump["documents"]}
    labels = {scan_id: f"scan{number}" for number, scan_id in enumerate(scan_ids(kb))}

    def fix(row: dict[str, Any]) -> tuple[Any, ...]:
        fixed = {}
        for key, value in row.items():
            if key == "shard":
                continue
            if key in ("doc_id", "owner_id") and value in paths:
                value = paths[value]
            fixed[key] = labels.get(value, value) if isinstance(value, str) else value
        return tuple(sorted(fixed.items(), key=lambda pair: pair[0]))

    return {table: sorted(map(fix, rows), key=repr) for table, rows in dump.items()}


def table_count(
    kb: KnowledgeBase, table: str, where: str = "1", params: tuple[Any, ...] = ()
) -> int:
    return int(kb.state.query(f"SELECT COUNT(*) AS n FROM {table} WHERE {where}", params)[0]["n"])


def iter_files(root: Path) -> Iterator[Path]:
    for folder, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if d != ".tct"]
        for name in names:
            yield Path(folder) / name
