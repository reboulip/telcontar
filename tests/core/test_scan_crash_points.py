"""Crash injection at EVERY durable boundary of a scan, with the product L1 pre-qualification.

``test_scan_resume.py`` samples some boundaries. This file covers them all, on a small tree: each
``fp_batch:<k>`` and ``commit_batch:<k>`` of both scans, every other scanner boundary, the cloud
release points, and three moments inside the pre-qualification sweep (a crash there is the one the
scanner has no hook for). For each point the scan is killed with a ``BaseException``, the engine is
restarted (a new ``Engine`` with a new ``RoutingJobStore``, the base opened again, the job
recovered), ``kb.scan`` resumes the very same job, and the end state is compared with a scan that
was never interrupted: same projection, same documents, same L1 stamps, one ``scan`` event per
scan, nothing classified twice.
"""

from __future__ import annotations

import threading
from contextlib import AsyncExitStack
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, cast

import pytest

from telcontar.core.client import InProcessClient
from telcontar.core.documents import ContentRepository
from telcontar.core.jobs import JobContext
from telcontar.core.state.prequal import prequalify
from telcontar.core.state.scan import PrequalContext, PrequalOutcome
from telcontar.core.state.status import PREQUAL_PRODUCER
from tests.support.scan import (
    Crash,
    CrashAt,
    RecordingCloud,
    base_of,
    build_tree,
    install,
    listing,
    mutate_tree,
    normalized_projection,
    open_client,
    recording_hook,
    scan_ids,
    scan_result,
    source_factory,
    start,
    table_count,
)

BATCHES = {"fingerprint_batch": 4, "commit_batch": 2}
# Files the fake source shows as cloud-only. In scan 1 only ``docs/file-4.txt`` exists; scan 2 sees
# all three (a move, a modification and a new file: each one is hashed, so each one is released).
OFFLINE = ("docs/brand-new.txt", "docs/file-4.txt", "notes/file-0.txt")

_AFTER_FINGERPRINTS = ["classify_done"]
_AFTER_COMMIT = ["commit_done", "catch_up_done", "prequal_done", "index_done"]
_END = ["history_appended", "result_checkpointed", "scan_work_cleared"]


def _boundaries(fp_batches: int, commit_batches: int, release: tuple[str, ...] = ()) -> list[str]:
    """The points of one scan, in the order the scanner reaches them."""
    return [
        "walk_done",
        *[f"fp_batch:{k}" for k in range(1, fp_batches + 1)],
        *_AFTER_FINGERPRINTS,
        *[f"commit_batch:{k}" for k in range(1, commit_batches + 1)],
        *_AFTER_COMMIT,
        *[f"release:{path}" for path in release],
        *_END,
    ]


# Scan 1 sees 8 new files (2 fingerprint batches of 4, 4 commit batches of 2). Scan 2 sees 9 files
# (3 fingerprint batches) and has 6 changes (3 commit batches).
SCAN_POINTS = {1: _boundaries(2, 4), 2: _boundaries(3, 3)}
RELEASE_POINTS = {
    1: _boundaries(2, 4, ("docs/file-4.txt",)),
    2: _boundaries(3, 3, OFFLINE),
}
# Moments inside the pre-qualification sweep: after the documents were written, after the first
# content was stamped, after the last content was written.
SWEEP_POINTS = ["sweep:documents_done", "sweep:in_contents", "sweep:contents_done"]


def _cases() -> list[Any]:
    """``(scan number, point, offline files)`` for every point of both scans."""
    cases: list[Any] = []
    for number, points in SCAN_POINTS.items():
        for point in (*points, *SWEEP_POINTS):
            cases.append(pytest.param(number, point, (), id=f"scan{number}-{point}"))
        for point in RELEASE_POINTS[number]:
            if point.startswith("release:"):
                cases.append(pytest.param(number, point, OFFLINE, id=f"scan{number}-{point}"))
    return cases


CASES = _cases()


@pytest.fixture(autouse=True)
def _a_crash_prints_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(threading, "excepthook", lambda args: None)


# -- crashing inside the pre-qualification sweep ------------------------------------------------------


class _CrashingProgress:
    """The job context the sweep sees, with ``progress`` raising ``Crash`` at the ``n``-th call. The
    sweep reports progress after each chunk of documents, then after each chunk of contents."""

    def __init__(self, ctx: JobContext, n: int, crash: SweepCrash) -> None:
        self._ctx = ctx
        self._n = n
        self._crash = crash
        self._calls = 0

    def __getattr__(self, name: str) -> Any:
        return getattr(self._ctx, name)

    def progress(self, done: int, total: int) -> None:
        self._ctx.progress(done, total)
        self._calls += 1
        if self._calls == self._n:
            self._crash.fire()


class SweepCrash:
    """The product ``prequalify`` hook, killed once at a chosen moment of its sweep."""

    def __init__(self, where: str, monkeypatch: pytest.MonkeyPatch) -> None:
        self.where = where
        self.fired = threading.Event()
        self._stamps = 0
        if where == "sweep:in_contents":
            original = ContentRepository.set_prequal

            def counting(repo: ContentRepository, content_id: str, *found: Any) -> bool:
                self._stamps += 1
                if self._stamps == 2:
                    self.fire()  # the second content is not stamped; the first one was
                return original(repo, content_id, *found)

            monkeypatch.setattr(ContentRepository, "set_prequal", counting)

    def fire(self) -> None:
        if not self.fired.is_set():
            self.fired.set()
            raise Crash(self.where)

    def __call__(self, pq: PrequalContext) -> PrequalOutcome:
        if self.where == "sweep:documents_done":
            pq = replace(pq, ctx=cast(JobContext, _CrashingProgress(pq.ctx, 1, self)))
        elif self.where == "sweep:contents_done":
            pq = replace(pq, ctx=cast(JobContext, _CrashingProgress(pq.ctx, 2, self)))
        outcome = prequalify(pq)
        return outcome


# -- one scenario -------------------------------------------------------------------------------------


@dataclass
class Outcome:
    results: list[dict[str, Any]] = field(default_factory=list)
    after_first: list[tuple[Any, ...]] = field(default_factory=list)
    final: dict[str, Any] = field(default_factory=dict)
    released: list[str] = field(default_factory=list)
    points: list[list[str]] = field(default_factory=list)


def stable(result: dict[str, Any], *skip: str) -> dict[str, Any]:
    """The part of a scan result that two runs of the same scan share."""
    dropped = {"scan_id", "duration_ms", *skip}
    return {key: value for key, value in result.items() if key not in dropped}


def _row(item: dict[str, Any]) -> tuple[Any, ...]:
    return (
        item["path"],
        item["state"],
        item["from"],
        item["duplicate"],
        item["content_id"],
        item["level"],
    )


async def final_state(client: InProcessClient, kb: str) -> dict[str, Any]:
    handle = base_of(client, kb)
    items = await listing(client, kb)
    documents = handle.state.query("SELECT path, prequal_producer FROM documents ORDER BY path")
    contents = handle.state.query(
        "SELECT content_id, prequal_producer FROM contents ORDER BY content_id"
    )
    return {
        "projection": normalized_projection(handle),
        "items": sorted(_row(item) for item in items),
        "stamps": (
            [(row["path"], row["prequal_producer"]) for row in documents],
            [(row["content_id"], row["prequal_producer"]) for row in contents],
        ),
        "scans": len(scan_ids(handle)),
        "work": table_count(handle, "scan_work"),
    }


async def run_scenario(
    tct_home: Path,
    base: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    crash: tuple[int, str] | None = None,
    offline: tuple[str, ...] = (),
    record: bool = False,
) -> Outcome:
    """Scan a tree of 8 files, change it (a move, a rename, a modification, a deletion, a copy and
    a new file), scan again, with the product pre-qualification. Kill scan ``crash[0]`` at
    ``crash[1]`` if asked, restart the engine and resume it. ``record`` notes the boundaries."""
    build_tree(base, 8)
    cloud = RecordingCloud()
    common: dict[str, Any] = {
        "prequalify": prequalify,
        "cloud": cloud,
        "source": source_factory(offline=offline),
        **BATCHES,
    }
    outcome = Outcome()
    async with AsyncExitStack() as stack:
        client = await stack.enter_async_context(open_client(tct_home))
        kb = await start(client, base)
        for number in (1, 2):
            if number == 2:
                outcome.after_first = sorted(_row(item) for item in await listing(client, kb))
                mutate_tree(base)
            if crash is not None and crash[0] == number:
                crasher: CrashAt | SweepCrash
                if crash[1].startswith("sweep:"):
                    crasher = SweepCrash(crash[1], monkeypatch)
                    options = {**common, "prequalify": crasher}
                else:
                    crasher = CrashAt(crash[1])
                    options = {**common, "hook": crasher}
                install(monkeypatch, **options)
                killed = (await client.call("kb.scan", {"kb": kb}))["job_id"]
                assert client.engine.jobs.join(killed, timeout=30)
                assert crasher.fired.is_set(), f"the scanner never reached {crash[1]}"
                assert client.engine.jobs.status(killed)["state"] == "running"  # nothing recorded
                await client.aclose()  # the process is gone; the writer lock goes with it
                client = await stack.enter_async_context(open_client(tct_home))
                await client.open_kb(base)
                assert (await client.job_status(killed))["state"] == "interrupted"
                install(monkeypatch, **common)
                resumed = await client.call("kb.scan", {"kb": kb})
                assert resumed["job_id"] == killed  # the same job, from its checkpoint
                status = await client.job_wait(killed, 60)
                assert status["state"] == "succeeded", status["error"]
                outcome.results.append(status["result"])
                assert status["result"]["scan_id"] == killed
            else:
                hook, points = recording_hook()
                install(monkeypatch, **common, **({"hook": hook} if record else {}))
                outcome.results.append(await scan_result(client, kb, prequalify=True))
                outcome.points.append(points)
        outcome.final = await final_state(client, kb)
        assert [r["scan_id"] for r in outcome.results] == scan_ids(base_of(client, kb))
    outcome.released = sorted("/".join(path.parts[-2:]) for path in cloud.released)
    return outcome


_CLEAN: dict[tuple[str, ...], Outcome] = {}


async def clean_outcome(
    tct_home: Path, scratch: Path, monkeypatch: pytest.MonkeyPatch, offline: tuple[str, ...]
) -> Outcome:
    """The run that was never interrupted (computed once per source configuration: it is the same
    for every crash point)."""
    if offline not in _CLEAN:
        _CLEAN[offline] = await run_scenario(
            tct_home, scratch / "clean", monkeypatch, offline=offline
        )
    return _CLEAN[offline]


# -- the tests ----------------------------------------------------------------------------------------


@pytest.mark.parametrize(("number", "point", "offline"), CASES)
async def test_a_crash_at_every_boundary_resumes_to_the_uninterrupted_state(
    tct_home: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    number: int,
    point: str,
    offline: tuple[str, ...],
) -> None:
    crashed = await run_scenario(
        tct_home, tmp_path / "crashed", monkeypatch, crash=(number, point), offline=offline
    )
    clean = await clean_outcome(tct_home, tmp_path, monkeypatch, offline)
    # a crash in scan 1 leaves a complete first scan, even before any change was made to the tree
    assert crashed.after_first == clean.after_first
    assert {row[1] for row in crashed.after_first} == {"new"} and len(crashed.after_first) == 8
    # a crash before the pre-qualification counts were checkpointed makes the resumed scan count
    # only what it redid (the sweep is idempotent: the records are complete, the counters are not)
    counters_may_be_short = point.startswith("sweep:") or point == "prequal_done"
    for index, (found, wanted) in enumerate(zip(crashed.results, clean.results, strict=True)):
        if index == number - 1 and counters_may_be_short:
            assert stable(found, "prequalified", "embedded_reads") == stable(
                wanted, "prequalified", "embedded_reads"
            )
            assert found["prequalified"] <= wanted["prequalified"]
            assert found["embedded_reads"] <= wanted["embedded_reads"]
        else:
            assert stable(found) == stable(wanted), f"scan {index + 1}"
    state, reference = crashed.final, clean.final
    assert state["items"] == reference["items"]
    assert state["projection"] == reference["projection"]  # same records, whatever crashed
    assert state["stamps"] == reference["stamps"]  # the same L1 stamps, document and content
    assert state["scans"] == reference["scans"] == 2  # exactly one ``scan`` event per scan
    assert state["work"] == 0
    assert crashed.released == clean.released  # no file released twice or forgotten
    assert {row[2] for row in state["items"]} <= {None} | {
        row[0] for row in crashed.after_first
    }  # a ``from`` is always a path the first scan knew
    kinds = [row[1] for row in state["items"]]
    assert kinds.count("moved") == 2  # a moved file stays moved: it was not classified again
    assert kinds.count("new") == 2 and kinds.count("missing") == 1 and kinds.count("modified") == 1
    assert len(kinds) == 10  # no document was created twice
    live = [row for row in state["items"] if row[1] != "missing"]
    assert {row[5] for row in live} == {"L1"}  # every live document ends at L1
    producers = {producer for _path, producer in state["stamps"][0]}
    assert producers == {PREQUAL_PRODUCER}


async def test_the_points_above_are_every_boundary_the_scanner_reaches(
    tct_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """If the scanner gains or loses a boundary, this test fails and the lists must follow."""
    plain = await run_scenario(tct_home, tmp_path / "plain", monkeypatch, record=True)
    assert plain.points == [SCAN_POINTS[1], SCAN_POINTS[2]]
    cloudy = await run_scenario(
        tct_home, tmp_path / "cloudy", monkeypatch, offline=OFFLINE, record=True
    )
    assert cloudy.points == [RELEASE_POINTS[1], RELEASE_POINTS[2]]
    covered = {param.values[1] for param in CASES}
    reached = {point for points in (*plain.points, *cloudy.points) for point in points}
    assert reached <= covered
    assert {point for point in covered if not point.startswith("sweep:")} == reached
    # every fingerprint and commit index of both scans is there
    assert {f"fp_batch:{k}" for k in (1, 2, 3)} <= covered
    assert {f"commit_batch:{k}" for k in (1, 2, 3, 4)} <= covered
