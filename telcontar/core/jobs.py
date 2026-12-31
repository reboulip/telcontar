"""Jobs: long operations that return a ``job_id`` at once and report progress.

``JobRunner`` runs each job on its own thread. A job handler is a plain synchronous function
that takes a ``JobContext``. The runner knows nothing about knowledge bases: durable storage is
an optional ``JobStore`` (the scanner supplies a SQLite one in Phase 29), and handlers are
registered by kind.

States: ``queued -> running -> succeeded | failed | cancelled``. A job that was ``running`` when
the process died becomes ``interrupted`` at the next ``recover()``; ``resume()`` runs it again
from its last checkpoint under the same ``job_id``.

Cancellation is cooperative: a thread cannot be killed, so a handler calls
``ctx.raise_if_cancelled()`` or ``ctx.checkpoint(...)`` at its own safe points.

A long-lived process (the daemon) stops with ``shutdown(interrupt=True)``: the next safe point raises
``JobInterrupted``, the job is recorded ``interrupted`` and keeps its checkpoint, so it resumes the
next time its base opens. That is not a cancel: a cancelled job does not resume.

A handler that raises a ``BaseException`` (not an ``Exception``) is treated as a crash: the job
stays ``running``. Tests use this to simulate a process kill.
"""

from __future__ import annotations

import logging
import math
import threading
from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Protocol

from telcontar.core.clock import Clock, now_iso, utc_now
from telcontar.core.errors import INTERNAL_HINT, ErrorCode, TctError
from telcontar.core.ids import new_ulid

logger = logging.getLogger(__name__)


class JobState(StrEnum):
    queued = "queued"
    running = "running"
    succeeded = "succeeded"
    failed = "failed"
    cancelled = "cancelled"
    interrupted = "interrupted"


TERMINAL_STATES = frozenset(
    {JobState.succeeded, JobState.failed, JobState.cancelled, JobState.interrupted}
)


class JobCancelled(Exception):
    """Raised inside a handler by ``raise_if_cancelled`` when the job was cancelled."""


class JobInterrupted(BaseException):
    """Raised at a safe point when the runner shuts down with ``interrupt=True``.

    A ``BaseException``, so that a handler's ``except Exception`` and ``except JobCancelled`` (which
    clear its work files) do not swallow it: the checkpoint must survive.
    """


@dataclass
class Job:
    """One job. ``to_dict`` is the public record; ``to_record`` is the full stored form."""

    job_id: str
    kind: str
    kb: str | None
    params: dict[str, Any]
    state: JobState = JobState.queued
    done: int = 0
    total: int | None = None
    result: dict[str, Any] | None = None
    error: dict[str, Any] | None = None
    checkpoint: dict[str, Any] | None = None
    created_at: str = ""
    started_at: str | None = None
    ended_at: str | None = None
    waiting: int = 0
    """Seconds the work waits for a service that limits it; 0 when it goes on. Not kept."""

    def to_dict(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "kind": self.kind,
            "kb": self.kb,
            "state": str(self.state),
            "progress": {"done": self.done, "total": self.total},
            "waiting": self.waiting,
            "result": self.result,
            "error": self.error,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "ended_at": self.ended_at,
        }

    def to_record(self) -> dict[str, Any]:
        record = self.to_dict()
        record["params"] = self.params
        record["checkpoint"] = self.checkpoint
        return record

    @classmethod
    def from_record(cls, record: dict[str, Any]) -> Job:
        progress = record.get("progress") or {}
        return cls(
            job_id=record["job_id"],
            kind=record["kind"],
            kb=record.get("kb"),
            params=record.get("params") or {},
            state=JobState(record["state"]),
            done=int(progress.get("done") or 0),
            total=progress.get("total"),
            result=record.get("result"),
            error=record.get("error"),
            checkpoint=record.get("checkpoint"),
            created_at=record.get("created_at") or "",
            started_at=record.get("started_at"),
            ended_at=record.get("ended_at"),
        )


class JobStore(Protocol):
    """Durable storage of jobs. The runner calls it from job threads: it must be thread-safe."""

    def save(self, job: Job) -> None: ...

    def get(self, job_id: str) -> Job | None: ...

    def load_unfinished(self) -> list[Job]:
        """Jobs a process that is gone left ``queued``, ``running`` or ``interrupted``."""
        ...


class MemoryJobStore:
    """A ``JobStore`` that keeps jobs in memory (the default; also used by tests)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._records: dict[str, dict[str, Any]] = {}

    def save(self, job: Job) -> None:
        with self._lock:
            self._records[job.job_id] = job.to_record()

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            record = self._records.get(job_id)
        return Job.from_record(record) if record else None

    def load_unfinished(self) -> list[Job]:
        with self._lock:
            records = list(self._records.values())
        unfinished = {JobState.queued, JobState.running, JobState.interrupted}
        return [Job.from_record(r) for r in records if JobState(r["state"]) in unfinished]


Emit = Callable[[dict[str, Any]], None]
WriteLock = Callable[[str | None], AbstractContextManager[Any]]


class JobContext:
    """What a handler sees: its parameters, progress, checkpoints and the cancel flag."""

    def __init__(self, runner: JobRunner, job: Job, cancel: threading.Event) -> None:
        self._runner = runner
        self._job = job
        self._cancel = cancel
        self.job_id = job.job_id
        self.kind = job.kind
        self.kb = job.kb
        self.params = job.params
        self.resume_state: dict[str, Any] | None = job.checkpoint
        self.now: Clock = runner.clock

    @property
    def cancelled(self) -> bool:
        return self._cancel.is_set()

    def raise_if_cancelled(self) -> None:
        if self._runner._interrupt.is_set():
            raise JobInterrupted(self.job_id)
        if self._cancel.is_set():
            raise JobCancelled(self.job_id)

    def progress(self, done: int, total: int | None = None) -> None:
        """Report progress. Does not persist and does not check cancellation."""
        self._runner._set_progress(self._job, done, total)

    def waiting(self, seconds: float) -> None:
        """Say that the work waits this long for a service that limits it, then 0."""
        self._job.waiting = math.ceil(seconds)

    def checkpoint(
        self,
        state: dict[str, Any] | None = None,
        done: int | None = None,
        total: int | None = None,
    ) -> None:
        """Persist the resume state and progress, then check cancellation."""
        self._runner._checkpoint(self._job, state, done, total)
        self.raise_if_cancelled()

    def write_lock(self) -> AbstractContextManager[Any]:
        """The write lock of this job's base. A no-op when the job has no base."""
        return self._runner._write_lock(self._job.kb)


JobHandler = Callable[[JobContext], dict[str, Any] | None]


class JobRunner:
    """Registers job kinds, runs jobs on threads and answers status and cancel calls."""

    def __init__(
        self,
        *,
        clock: Clock = utc_now,
        emit: Emit | None = None,
        store: JobStore | None = None,
        write_lock: WriteLock | None = None,
        explain: Callable[[str | None, BaseException], TctError | None] | None = None,
    ) -> None:
        self.clock = clock
        self._emit = emit
        self._store: JobStore = store if store is not None else MemoryJobStore()
        self._write_lock: WriteLock = write_lock or (lambda _kb: nullcontext())
        self._explain = explain or (lambda _kb, _exc: None)
        self._lock = threading.RLock()
        self._handlers: dict[str, tuple[JobHandler, bool]] = {}
        self._jobs: dict[str, Job] = {}
        self._cancels: dict[str, threading.Event] = {}
        self._threads: dict[str, threading.Thread] = {}
        self._interrupt = threading.Event()

    # -- registration and start ---------------------------------------------------------

    def register(self, kind: str, handler: JobHandler, *, exclusive: bool = True) -> None:
        """Register a job kind. An exclusive kind runs once at a time per base."""
        with self._lock:
            self._handlers[kind] = (handler, exclusive)

    def start(self, kind: str, kb: str | None = None, params: dict[str, Any] | None = None) -> Job:
        with self._lock:
            handler, exclusive = self._handler(kind)
            if exclusive:
                self._refuse_if_running(kind, kb)
            job = Job(
                job_id=new_ulid(),
                kind=kind,
                kb=kb,
                params=dict(params or {}),
                created_at=now_iso(self.clock),
            )
            self._jobs[job.job_id] = job
            self._store.save(job)
            self._launch(job, handler)
            return job

    def resume(self, job_id: str) -> Job:
        """Run an interrupted job again from its last checkpoint, under the same id."""
        with self._lock:
            job = self.get(job_id)
            if job.state != JobState.interrupted:
                raise TctError(
                    ErrorCode.invalid_argument,
                    f"job {job_id} is {job.state}, only an interrupted job can resume",
                )
            handler, exclusive = self._handler(job.kind)
            if exclusive:
                self._refuse_if_running(job.kind, job.kb)
            job.state = JobState.queued
            job.ended_at = None
            self._store.save(job)
            self._launch(job, handler)
            return job

    def recover(self) -> list[Job]:
        """Mark the jobs a dead process left unfinished as ``interrupted``."""
        recovered = []
        with self._lock:
            for job in self._store.load_unfinished():
                if job.job_id in self._jobs:
                    continue
                self._jobs[job.job_id] = job
                if job.state != JobState.interrupted:  # an earlier open already recorded it
                    job.state = JobState.interrupted
                    self._store.save(job)
                    self._emit_state(job)
                recovered.append(job)
        return recovered

    # -- queries -------------------------------------------------------------------------

    def get(self, job_id: str) -> Job:
        with self._lock:
            job = self._jobs.get(job_id)
        if job is None:
            job = self._store.get(job_id)
        if job is None:
            raise TctError(ErrorCode.job_not_found, f"no job {job_id}")
        return job

    def status(self, job_id: str) -> dict[str, Any]:
        with self._lock:
            return self.get(job_id).to_dict()

    def jobs(self, kb: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            return [j.to_dict() for j in self._jobs.values() if kb is None or j.kb == kb]

    def cancel(self, job_id: str) -> dict[str, Any]:
        """Ask a job to stop. The state changes when the handler reaches a safe point."""
        with self._lock:
            job = self.get(job_id)
            if job.state not in TERMINAL_STATES:
                cancel = self._cancels.get(job_id)
                if cancel is not None:
                    cancel.set()
            return job.to_dict()

    def join(self, job_id: str, timeout: float | None = None) -> bool:
        """Block until the job's thread ends. Return True if it ended."""
        with self._lock:
            thread = self._threads.get(job_id)
        if thread is None:
            return True
        thread.join(timeout)
        return not thread.is_alive()

    def fail(self, job_id: str, code: ErrorCode, message: str, hint: str = "") -> Job:
        """Record an unfinished job as ``failed`` (for a job that cannot resume)."""
        with self._lock:
            job = self.get(job_id)
            if job.state in TERMINAL_STATES and job.state != JobState.interrupted:
                return job
            self._jobs.setdefault(job_id, job)
            self._finish(job, JobState.failed, error=_error_record(TctError(code, message, hint)))
            return job

    def shutdown(self, timeout: float = 5.0, *, interrupt: bool = False) -> None:
        """Stop every job and wait up to ``timeout`` seconds in total for the threads.

        By default the jobs are cancelled (they will not resume). With ``interrupt=True`` they stop
        at their next safe point as ``interrupted``, keep their checkpoint and resume later.
        """
        with self._lock:
            if interrupt:
                self._interrupt.set()
            else:
                for event in self._cancels.values():
                    event.set()
            threads = list(self._threads.values())
        deadline = threading.Event()
        timer = threading.Timer(timeout, deadline.set)
        timer.start()
        try:
            for thread in threads:
                while thread.is_alive() and not deadline.is_set():
                    thread.join(0.02)
        finally:
            timer.cancel()

    # -- internals -------------------------------------------------------------------------

    def _handler(self, kind: str) -> tuple[JobHandler, bool]:
        try:
            return self._handlers[kind]
        except KeyError:
            raise TctError(ErrorCode.not_supported, f"unknown job kind: {kind}") from None

    def _refuse_if_running(self, kind: str, kb: str | None) -> None:
        for other in self._jobs.values():
            busy = other.state in (JobState.queued, JobState.running)
            if busy and other.kind == kind and other.kb == kb:
                raise TctError(
                    ErrorCode.job_running,
                    f"a {kind} job is already running (job {other.job_id})",
                    "Wait for it, or cancel it.",
                    {"job_id": other.job_id},
                )

    def _launch(self, job: Job, handler: JobHandler) -> None:
        cancel = threading.Event()
        self._cancels[job.job_id] = cancel
        context = JobContext(self, job, cancel)
        thread = threading.Thread(
            target=self._run,
            args=(job, handler, context),
            name=f"tct-job-{job.kind}",
            daemon=True,
        )
        self._threads[job.job_id] = thread
        self._emit_state(job)
        thread.start()

    def _run(self, job: Job, handler: JobHandler, context: JobContext) -> None:
        with self._lock:
            job.state = JobState.running
            job.started_at = job.started_at or now_iso(self.clock)
            self._store.save(job)
            self._emit_state(job)
        try:
            result = handler(context)
        except JobCancelled:
            self._finish(job, JobState.cancelled)
        except JobInterrupted:
            self._finish(job, JobState.interrupted)
        except TctError as exc:
            if exc.code == ErrorCode.internal:
                logger.exception("job %s (%s) failed", job.job_id, job.kind)
            self._finish(job, JobState.failed, error=_error_record(exc))
        except Exception as exc:
            logger.exception("job %s (%s) failed", job.job_id, job.kind)
            named = self._explain(job.kb, exc) or TctError(
                ErrorCode.internal,
                f"{type(exc).__name__} in {job.kind} job",
                INTERNAL_HINT,
            )
            self._finish(job, JobState.failed, error=_error_record(named))
        else:
            self._finish(job, JobState.succeeded, result=result or {})

    def _finish(
        self,
        job: Job,
        state: JobState,
        *,
        result: dict[str, Any] | None = None,
        error: dict[str, Any] | None = None,
    ) -> None:
        with self._lock:
            job.state = state
            job.result = result
            job.error = error
            job.ended_at = now_iso(self.clock)
            self._store.save(job)
            self._emit_state(job)

    def _set_progress(self, job: Job, done: int, total: int | None) -> None:
        with self._lock:
            job.done = done
            if total is not None:
                job.total = total
        self._emit_progress(job)

    def _checkpoint(
        self, job: Job, state: dict[str, Any] | None, done: int | None, total: int | None
    ) -> None:
        with self._lock:
            if state is not None:
                job.checkpoint = state
            if done is not None:
                job.done = done
            if total is not None:
                job.total = total
            self._store.save(job)
        self._emit_progress(job)

    def _emit_state(self, job: Job) -> None:
        self._send(
            {
                "type": "job.state",
                "kb": job.kb,
                "job_id": job.job_id,
                "kind": job.kind,
                "state": str(job.state),
            }
        )

    def _emit_progress(self, job: Job) -> None:
        self._send(
            {
                "type": "job.progress",
                "kb": job.kb,
                "job_id": job.job_id,
                "kind": job.kind,
                "done": job.done,
                "total": job.total,
            }
        )

    def _send(self, event: dict[str, Any]) -> None:
        if self._emit is None:
            return
        event["at"] = now_iso(self.clock)
        self._emit(event)


def _error_record(exc: TctError) -> dict[str, Any]:
    return exc.to_dict()
