"""Durable jobs: ``SqliteJobStore`` on ``state.db`` and ``RoutingJobStore`` across bases."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from pathlib import Path

import pytest

from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.home import TctHome
from telcontar.core.ids import new_ulid
from telcontar.core.jobs import Job, JobRunner, JobState, MemoryJobStore
from telcontar.core.repository.base import KnowledgeBase, init_base, open_base
from telcontar.core.state.jobstore import RoutingJobStore, SqliteJobStore
from tests.support.clock import FakeClock
from tests.support.repository import counter_ids
from tests.support.scan import build_tree, open_client, scan_result, start

AT = "2026-12-05T09:00:00.000Z"


def make_job(kb: str | None = "KB1", state: JobState = JobState.running, **fields: object) -> Job:
    values: dict[str, object] = {"created_at": AT, "kind": "scan", "params": {}}
    values.update(fields)
    return Job(job_id=new_ulid(), kb=kb, state=state, **values)  # type: ignore[arg-type]


@pytest.fixture
def kb(tmp_path: Path, home: TctHome, fake_clock: FakeClock) -> Iterator[KnowledgeBase]:
    root = tmp_path / "base"
    root.mkdir()
    ids = counter_ids()
    init_base(home, root, clock=fake_clock, new_id=ids.new, version="test")
    handle = open_base(home, root, clock=fake_clock, new_id=ids.new, version="test")
    yield handle
    handle.close()


@pytest.fixture
def store(kb: KnowledgeBase) -> SqliteJobStore:
    return SqliteJobStore(kb.state)


# -- SqliteJobStore -----------------------------------------------------------------------------


def test_a_job_round_trips_with_every_field(store: SqliteJobStore) -> None:
    job = make_job(
        "KB1",
        JobState.succeeded,
        params={"actor": "cli", "n": [1, 2]},
        done=7,
        total=9,
        result={"counts": {"new": 3}},
        error={"code": "internal", "message": "m", "hint": "h"},
        checkpoint={"phase": "commit", "next": 4},
        started_at=AT,
        ended_at="2026-12-05T09:00:05.000Z",
    )
    store.save(job)
    assert store.get(job.job_id) == job


def test_saving_again_replaces_the_job(store: SqliteJobStore) -> None:
    job = make_job()
    store.save(job)
    job.state, job.done, job.checkpoint = JobState.interrupted, 5, {"phase": "commit"}
    store.save(job)
    loaded = store.get(job.job_id)
    assert loaded is not None and loaded.state == JobState.interrupted
    assert (loaded.done, loaded.checkpoint) == (5, {"phase": "commit"})
    assert [j.job_id for j in store.load_unfinished()] == [job.job_id]


def test_an_unknown_job_is_none(store: SqliteJobStore) -> None:
    assert store.get(new_ulid()) is None


def test_load_unfinished_returns_only_queued_running_and_interrupted_jobs_oldest_first(
    store: SqliteJobStore,
) -> None:
    wanted = [
        make_job(state=JobState.queued, created_at="2026-12-05T09:00:01.000Z"),
        make_job(state=JobState.running, created_at="2026-12-05T09:00:02.000Z"),
        make_job(state=JobState.interrupted, created_at="2026-12-05T09:00:03.000Z"),
    ]
    for job in (
        wanted[2],
        wanted[1],
        make_job(state=JobState.succeeded),
        make_job(state=JobState.failed),
        make_job(state=JobState.cancelled),
        wanted[0],
    ):
        store.save(job)
    assert [j.job_id for j in store.load_unfinished()] == [j.job_id for j in wanted]


def test_text_that_json_would_escape_survives(store: SqliteJobStore) -> None:
    lone = chr(0xD800)  # a lone surrogate cannot be stored as UTF-8: the store must not need to
    job = make_job(params={"name": f"caf{chr(0xE9)} {lone} {chr(0x1F600)}"})
    store.save(job)
    loaded = store.get(job.job_id)
    assert loaded is not None and loaded.params == job.params


def test_a_damaged_row_is_skipped_when_loading_and_refused_by_get(
    kb: KnowledgeBase, store: SqliteJobStore
) -> None:
    good = make_job()
    store.save(good)
    with kb.state.transaction() as conn:
        conn.execute(
            "INSERT INTO jobs(job_id, kind, kb, state, params_json, created_at) "
            "VALUES('BAD', 'scan', 'KB1', 'running', '{not json', ?)",
            (AT,),
        )
        conn.execute(
            "INSERT INTO jobs(job_id, kind, kb, state, created_at) "
            "VALUES('ODD', 'scan', 'KB1', 'running', ?)",
            (AT,),
        )
        conn.execute("UPDATE jobs SET state = 'bogus' WHERE job_id = 'ODD'")
    assert [j.job_id for j in store.load_unfinished()] == [good.job_id]
    with pytest.raises(TctError) as caught:
        store.get("BAD")
    assert caught.value.code == ErrorCode.internal
    with pytest.raises(TctError):
        store.get("ODD")


def test_several_threads_can_save_at_once(store: SqliteJobStore) -> None:
    jobs = [make_job() for _ in range(40)]
    errors: list[BaseException] = []

    def work(chunk: list[Job]) -> None:
        try:
            for job in chunk:
                for done in (1, 2, 3):
                    job.done = done
                    store.save(job)
        except BaseException as exc:  # noqa: BLE001 - reported below
            errors.append(exc)

    threads = [threading.Thread(target=work, args=(jobs[i::4],)) for i in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert errors == []
    assert sorted(j.job_id for j in store.load_unfinished()) == sorted(j.job_id for j in jobs)
    assert {j.done for j in store.load_unfinished()} == {3}


def test_a_closed_index_is_a_tct_error(kb: KnowledgeBase, store: SqliteJobStore) -> None:
    job = make_job()
    store.save(job)
    kb.state.close()
    with pytest.raises(TctError) as caught:
        store.get(job.job_id)
    assert caught.value.code == ErrorCode.internal
    with pytest.raises(TctError):
        store.save(job)


# -- RoutingJobStore ----------------------------------------------------------------------------


def test_jobs_go_to_the_store_of_their_base() -> None:
    router, one, two = RoutingJobStore(), MemoryJobStore(), MemoryJobStore()
    router.attach("A", one)
    router.attach("B", two)
    job_a, job_b = make_job("A"), make_job("B")
    router.save(job_a)
    router.save(job_b)
    assert one.get(job_a.job_id) is not None and one.get(job_b.job_id) is None
    assert two.get(job_b.job_id) is not None and two.get(job_a.job_id) is None
    assert router.get(job_a.job_id) == job_a and router.get(job_b.job_id) == job_b
    assert {j.job_id for j in router.load_unfinished()} == {job_a.job_id, job_b.job_id}


def test_a_job_without_an_attached_base_lives_in_memory() -> None:
    router = RoutingJobStore()
    for job in (make_job(None), make_job("NOT-ATTACHED")):
        router.save(job)
        assert router.get(job.job_id) == job
    assert router.load_unfinished() == []  # those belong to this live process, not to a dead one
    assert router.get(new_ulid()) is None


def test_a_detached_base_is_no_longer_reachable() -> None:
    router, mine = RoutingJobStore(), MemoryJobStore()
    router.attach("A", mine)
    job = make_job("A")
    router.save(job)
    assert router.attached("A")
    router.detach("A")
    router.detach("A")  # twice is fine
    assert not router.attached("A")
    assert router.get(job.job_id) is None and router.load_unfinished() == []
    runner = JobRunner(store=router)
    with pytest.raises(TctError) as caught:
        runner.get(job.job_id)
    assert caught.value.code == ErrorCode.job_not_found
    router.attach("A", mine)  # opening the base again brings its jobs back
    assert router.get(job.job_id) == job


def test_the_runner_recovers_the_unfinished_jobs_of_attached_bases_only(
    fake_clock: FakeClock,
) -> None:
    router, attached, other = RoutingJobStore(), MemoryJobStore(), MemoryJobStore()
    router.attach("A", attached)
    mine, theirs = make_job("A"), make_job("B")
    attached.save(mine)
    other.save(theirs)  # base B is not attached here: its job is not ours to touch
    runner = JobRunner(clock=fake_clock, store=router)
    assert [j.job_id for j in runner.recover()] == [mine.job_id]
    assert runner.status(mine.job_id)["state"] == "interrupted"
    stored = attached.get(mine.job_id)
    assert stored is not None and stored.state == JobState.interrupted
    other_job = other.get(theirs.job_id)
    assert other_job is not None and other_job.state == JobState.running


# -- through the engine ---------------------------------------------------------------------------


async def test_open_attaches_a_writable_base_and_close_detaches_it(
    tct_home: Path, tmp_path: Path
) -> None:
    base = tmp_path / "base"
    build_tree(base, 2)
    async with open_client(tct_home) as client:
        router = client.engine.job_store
        assert isinstance(router, RoutingJobStore)
        kb = await start(client, base)
        assert router.attached(kb)
        result = await scan_result(client, kb)
        job = router.get(result["scan_id"])
        assert job is not None and job.state == JobState.succeeded
        assert job.result == result and job.kb == kb
        await client.close_kb(kb)
        assert not router.attached(kb)
        assert router.get(result["scan_id"]) is None
        await client.open_kb(base)  # the finished job is back with its base
        loaded = router.get(result["scan_id"])
        assert loaded is not None and loaded.state == JobState.succeeded


async def test_a_job_a_crash_left_running_is_interrupted_when_the_base_opens_again(
    tct_home: Path, tmp_path: Path
) -> None:
    base = tmp_path / "base"
    build_tree(base, 2)
    async with open_client(tct_home) as first:
        kb = await start(first, base)
        router = first.engine.job_store
        assert isinstance(router, RoutingJobStore)
        job = make_job(kb, JobState.running, started_at=AT)
        router.save(job)  # a job the process never finished
    async with open_client(tct_home) as second:
        await second.open_kb(base)
        status = await second.job_status(job.job_id)
        assert status["state"] == "interrupted"
        stored = SqliteJobStore(second.engine.resolve_kb(kb).state).get(job.job_id)  # type: ignore[arg-type]
        assert stored is not None and stored.state == JobState.interrupted


async def test_a_read_only_base_is_not_attached_and_its_running_job_is_left_alone(
    tct_home: Path, tmp_path: Path
) -> None:
    base = tmp_path / "base"
    build_tree(base, 2)
    async with open_client(tct_home) as writer:
        kb = await start(writer, base)
        job = make_job(kb, JobState.running, started_at=AT)
        writer_router = writer.engine.job_store
        assert isinstance(writer_router, RoutingJobStore)
        writer_router.save(job)  # running here, in the process that holds the writer lock
        async with open_client(tct_home) as reader:
            opened = await reader.open_kb(base)
            assert opened["read_only"] is True
            reader_router = reader.engine.job_store
            assert isinstance(reader_router, RoutingJobStore)
            assert not reader_router.attached(kb)
            with pytest.raises(TctError) as caught:
                await reader.job_status(job.job_id)
            assert caught.value.code == ErrorCode.job_not_found
        stored = writer_router.get(job.job_id)
        assert stored is not None and stored.state == JobState.running  # nobody touched it


async def test_the_default_engine_keeps_its_jobs_in_memory_and_opening_still_works(
    tct_home: Path, tmp_path: Path
) -> None:
    base = tmp_path / "base"
    build_tree(base, 2)
    async with open_client(tct_home, durable=False) as client:
        assert client.engine.job_store is None
        kb = await start(client, base)
        result = await scan_result(client, kb)
        assert result["counts"]["new"] == 2
        await client.close_kb(kb)
        await client.open_kb(base)
