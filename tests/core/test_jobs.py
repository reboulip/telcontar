"""The job runner: lifecycle, cancellation, checkpoints, crash recovery and resume."""

from __future__ import annotations

import threading
from contextlib import contextmanager
from typing import Any

import pytest

from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.jobs import Job, JobContext, JobRunner, JobState, MemoryJobStore
from tests.support.clock import FakeClock


class Crash(BaseException):
    """Simulates a process kill: the runner must not treat it as an ordinary failure."""


def _runner(
    clock: FakeClock,
    events: list[dict[str, Any]] | None = None,
    store: MemoryJobStore | None = None,
) -> JobRunner:
    return JobRunner(
        clock=clock,
        emit=events.append if events is not None else None,
        store=store,
    )


def _finish(runner: JobRunner, job: Job) -> dict[str, Any]:
    assert runner.join(job.job_id, timeout=5)
    return runner.status(job.job_id)


def test_a_job_runs_to_success_and_reports_its_result(fake_clock: FakeClock) -> None:
    events: list[dict[str, Any]] = []
    runner = _runner(fake_clock, events)
    runner.register("demo", lambda ctx: {"answer": 42})
    job = runner.start("demo", kb="KB1", params={"x": 1})
    status = _finish(runner, job)
    assert status["state"] == "succeeded"
    assert status["result"] == {"answer": 42}
    assert status["error"] is None
    assert status["kb"] == "KB1"
    assert status["created_at"] == status["started_at"] == status["ended_at"]
    states = [e["state"] for e in events if e["type"] == "job.state"]
    assert states == ["queued", "running", "succeeded"]
    assert all({"type", "kb", "at", "job_id"} <= set(e) for e in events)


def test_a_handler_that_returns_nothing_gives_an_empty_result(fake_clock: FakeClock) -> None:
    runner = _runner(fake_clock)
    runner.register("demo", lambda ctx: None)
    assert _finish(runner, runner.start("demo"))["result"] == {}


def test_a_tct_error_marks_the_job_failed_with_its_code(fake_clock: FakeClock) -> None:
    def handler(ctx: JobContext) -> None:
        raise TctError(ErrorCode.budget_exceeded, "too expensive", "raise the cap")

    runner = _runner(fake_clock)
    runner.register("demo", handler)
    status = _finish(runner, runner.start("demo"))
    assert status["state"] == "failed"
    assert status["error"] == {
        "code": "budget_exceeded",
        "message": "too expensive",
        "hint": "raise the cap",
    }


def test_an_unexpected_exception_is_internal_and_does_not_leak_its_message(
    fake_clock: FakeClock,
) -> None:
    def handler(ctx: JobContext) -> None:
        raise ValueError("secret document text")

    runner = _runner(fake_clock)
    runner.register("demo", handler)
    status = _finish(runner, runner.start("demo"))
    assert status["state"] == "failed"
    assert status["error"]["code"] == "internal"
    assert "ValueError" in status["error"]["message"]
    assert "secret" not in status["error"]["message"]


def test_cancel_is_cooperative(fake_clock: FakeClock) -> None:
    started = threading.Event()

    def handler(ctx: JobContext) -> dict[str, Any]:
        started.set()
        while True:
            ctx.raise_if_cancelled()
            threading.Event().wait(0.005)

    runner = _runner(fake_clock)
    runner.register("demo", handler)
    job = runner.start("demo")
    assert started.wait(5)
    assert runner.cancel(job.job_id)["state"] in {"running", "queued"}
    assert _finish(runner, job)["state"] == "cancelled"


def test_cancelling_a_finished_job_changes_nothing(fake_clock: FakeClock) -> None:
    runner = _runner(fake_clock)
    runner.register("demo", lambda ctx: {})
    job = runner.start("demo")
    _finish(runner, job)
    assert runner.cancel(job.job_id)["state"] == "succeeded"


def test_checkpoint_persists_state_and_then_honours_cancel(fake_clock: FakeClock) -> None:
    store = MemoryJobStore()
    proceed = threading.Event()
    checkpointed = threading.Event()

    def handler(ctx: JobContext) -> dict[str, Any]:
        ctx.checkpoint({"phase": "walk"}, done=1, total=4)
        checkpointed.set()
        proceed.wait(5)
        ctx.checkpoint({"phase": "hash"}, done=2)  # raises: cancelled meanwhile
        return {}

    runner = _runner(fake_clock, store=store)
    runner.register("demo", handler)
    job = runner.start("demo")
    assert checkpointed.wait(5)
    saved = store.get(job.job_id)
    assert saved is not None
    assert (saved.checkpoint, saved.done, saved.total) == ({"phase": "walk"}, 1, 4)
    runner.cancel(job.job_id)
    proceed.set()
    assert _finish(runner, job)["state"] == "cancelled"
    final = store.get(job.job_id)
    assert final is not None and final.checkpoint == {"phase": "hash"}


def test_progress_is_reported_as_an_event(fake_clock: FakeClock) -> None:
    events: list[dict[str, Any]] = []

    def handler(ctx: JobContext) -> None:
        ctx.progress(1, 3)
        ctx.progress(2)

    runner = _runner(fake_clock, events)
    runner.register("demo", handler)
    _finish(runner, runner.start("demo", kb="KB1"))
    progress = [(e["done"], e["total"]) for e in events if e["type"] == "job.progress"]
    assert progress == [(1, 3), (2, 3)]


def test_an_exclusive_kind_runs_once_per_base(fake_clock: FakeClock) -> None:
    gate = threading.Event()
    runner = _runner(fake_clock)
    runner.register("demo", lambda ctx: gate.wait(5) and {})
    first = runner.start("demo", kb="KB1")
    with pytest.raises(TctError) as caught:
        runner.start("demo", kb="KB1")
    assert caught.value.code == ErrorCode.job_running
    assert caught.value.data == {"job_id": first.job_id}
    other = runner.start("demo", kb="KB2")  # another base is free
    gate.set()
    _finish(runner, first)
    _finish(runner, other)
    again = runner.start("demo", kb="KB1")  # finished: allowed again
    _finish(runner, again)


def test_a_non_exclusive_kind_may_run_twice(fake_clock: FakeClock) -> None:
    gate = threading.Event()
    runner = _runner(fake_clock)
    runner.register("demo", lambda ctx: gate.wait(5) and {}, exclusive=False)
    jobs = [runner.start("demo", kb="KB1"), runner.start("demo", kb="KB1")]
    gate.set()
    for job in jobs:
        assert _finish(runner, job)["state"] == "succeeded"


def test_unknown_kind_and_unknown_job(fake_clock: FakeClock) -> None:
    runner = _runner(fake_clock)
    with pytest.raises(TctError) as kind:
        runner.start("nope")
    assert kind.value.code == ErrorCode.not_supported
    with pytest.raises(TctError) as missing:
        runner.status("01ARZ3NDEKTSV4RRFFQ69G5FAV")
    assert missing.value.code == ErrorCode.job_not_found


def test_a_crash_leaves_the_job_running_then_recover_and_resume_finish_it(
    fake_clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(threading, "excepthook", lambda args: None)  # a crash prints nothing
    store = MemoryJobStore()
    seen: list[dict[str, Any] | None] = []

    def handler(ctx: JobContext) -> dict[str, Any]:
        seen.append(ctx.resume_state)
        if ctx.resume_state is None:
            ctx.checkpoint({"phase": "hash", "n": 7})
            raise Crash
        return {"resumed_from": ctx.resume_state}

    first = _runner(fake_clock, store=store)
    first.register("demo", handler)
    job = first.start("demo", kb="KB1")
    first.join(job.job_id, timeout=5)
    assert first.status(job.job_id)["state"] == "running"  # nobody recorded an end

    second = _runner(fake_clock, store=store)  # "the process restarted"
    second.register("demo", handler)
    assert [j.job_id for j in second.recover()] == [job.job_id]
    assert second.status(job.job_id)["state"] == "interrupted"

    resumed = second.resume(job.job_id)
    assert resumed.job_id == job.job_id
    status = _finish(second, resumed)
    assert status["state"] == "succeeded"
    assert status["result"] == {"resumed_from": {"phase": "hash", "n": 7}}
    assert seen == [None, {"phase": "hash", "n": 7}]


def test_only_an_interrupted_job_can_resume(fake_clock: FakeClock) -> None:
    runner = _runner(fake_clock)
    runner.register("demo", lambda ctx: {})
    job = runner.start("demo")
    _finish(runner, job)
    with pytest.raises(TctError) as caught:
        runner.resume(job.job_id)
    assert caught.value.code == ErrorCode.invalid_argument


def test_recover_ignores_finished_jobs(fake_clock: FakeClock) -> None:
    store = MemoryJobStore()
    first = _runner(fake_clock, store=store)
    first.register("demo", lambda ctx: {})
    _finish(first, first.start("demo"))
    assert _runner(fake_clock, store=store).recover() == []


def test_shutdown_cancels_running_jobs(fake_clock: FakeClock) -> None:
    started = threading.Event()

    def handler(ctx: JobContext) -> None:
        started.set()
        while True:
            ctx.raise_if_cancelled()
            threading.Event().wait(0.005)

    runner = _runner(fake_clock)
    runner.register("demo", handler)
    job = runner.start("demo")
    assert started.wait(5)
    runner.shutdown(timeout=5)
    assert runner.status(job.job_id)["state"] == "cancelled"


def test_the_write_lock_is_the_one_given_for_the_jobs_base(fake_clock: FakeClock) -> None:
    taken: list[str | None] = []

    @contextmanager
    def lock(kb: str | None) -> Any:
        taken.append(kb)
        yield

    def handler(ctx: JobContext) -> None:
        with ctx.write_lock():
            pass

    runner = JobRunner(clock=fake_clock, write_lock=lock)
    runner.register("demo", handler)
    _finish(runner, runner.start("demo", kb="KB1"))
    assert taken == ["KB1"]


def test_the_record_form_round_trips() -> None:
    job = Job(
        job_id="J",
        kind="scan",
        kb="KB",
        params={"a": 1},
        state=JobState.interrupted,
        done=3,
        total=9,
        checkpoint={"phase": "walk"},
        created_at="2026-12-05T09:00:00.000Z",
    )
    assert Job.from_record(job.to_record()) == job
    assert "params" not in job.to_dict() and "checkpoint" not in job.to_dict()


def test_job_events_carry_the_kind(fake_clock: FakeClock) -> None:
    events: list[dict[str, Any]] = []
    runner = _runner(fake_clock, events)

    def handler(ctx: JobContext) -> None:
        ctx.progress(1, 2)

    runner.register("demo", handler)
    _finish(runner, runner.start("demo"))
    assert {e["kind"] for e in events} == {"demo"}
    assert any(e["type"] == "job.progress" for e in events)


def test_an_interrupting_shutdown_keeps_the_checkpoint_and_the_job_resumes(
    fake_clock: FakeClock,
) -> None:
    store = MemoryJobStore()
    reached = threading.Event()

    def handler(ctx: JobContext) -> dict[str, Any]:
        if ctx.resume_state:
            return {"resumed_from": ctx.resume_state["step"]}
        ctx.checkpoint({"step": 3}, done=3, total=10)
        reached.set()
        while True:
            ctx.raise_if_cancelled()
            threading.Event().wait(0.005)

    first = _runner(fake_clock, store=store)
    first.register("demo", handler)
    job = first.start("demo", kb="KB1")
    assert reached.wait(5)
    first.shutdown(timeout=5, interrupt=True)
    assert first.status(job.job_id)["state"] == "interrupted"

    second = _runner(fake_clock, store=store)
    second.register("demo", handler)
    assert [j.job_id for j in second.recover()] == [job.job_id]
    second.resume(job.job_id)
    status = _finish(second, second.get(job.job_id))
    assert status["state"] == "succeeded"
    assert status["result"] == {"resumed_from": 3}


def test_a_cancelling_shutdown_is_not_resumable(fake_clock: FakeClock) -> None:
    started = threading.Event()

    def handler(ctx: JobContext) -> None:
        started.set()
        while True:
            ctx.raise_if_cancelled()
            threading.Event().wait(0.005)

    runner = _runner(fake_clock)
    runner.register("demo", handler)
    job = runner.start("demo")
    assert started.wait(5)
    runner.shutdown(timeout=5)
    assert runner.status(job.job_id)["state"] == "cancelled"
    with pytest.raises(TctError) as caught:
        runner.resume(job.job_id)
    assert caught.value.code == ErrorCode.invalid_argument


def test_fail_records_an_interrupted_job_as_failed(fake_clock: FakeClock) -> None:
    store = MemoryJobStore()
    runner = _runner(fake_clock, store=store)
    runner.register("demo", lambda ctx: {})
    job = Job(job_id="J1", kind="demo", kb="KB1", params={}, state=JobState.interrupted)
    store.save(job)
    assert [j.job_id for j in runner.recover()] == ["J1"]
    failed = runner.fail("J1", ErrorCode.internal, "cannot resume", "Start it again.")
    assert failed.state == JobState.failed
    assert runner.status("J1")["error"]["message"] == "cannot resume"
    assert runner.fail("J1", ErrorCode.internal, "again").error["message"] == "cannot resume"
