"""Durable jobs: a ``JobStore`` on the ``jobs`` table of one base's ``state.db``, and a router.

``SqliteJobStore`` keeps every job of one base in ``state.db`` (local state, never in the shared
folder). A job a dead process left ``queued``, ``running`` or ``interrupted`` comes back from
``load_unfinished``, and the runner's ``recover()`` marks it ``interrupted`` (if it is not yet) so
``kb.scan`` can resume it, however many times the base was opened since the crash.

The engine has one ``JobRunner`` for all bases, so it needs one store that knows them all:
``RoutingJobStore``. ``kb.open`` attaches the store of a **writable** base (a read-only base has
no ``jobs`` of its own to recover: a running job there belongs to the process that holds the
writer lock) and ``kb.close`` detaches it. A job whose base is not attached (no base at all, or
a base that was never attached) lives in memory, so such jobs still run, without surviving a
restart. After ``kb.close`` the store no longer reaches the jobs saved by that base: a job from an
earlier process gives ``job_not_found``, while a job this process started stays reachable, because
the runner keeps it in memory.

Both stores are thread-safe: ``StateDB.transaction`` holds its lock. A SQLite error is already a
``TctError`` there; a stored job that no longer decodes raises ``internal`` from ``get`` and is
skipped, with a warning, by ``load_unfinished`` (a damaged row must not stop a base from opening).
"""

from __future__ import annotations

import json
import logging
import threading
from typing import Any

from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.jobs import Job, JobState, JobStore, MemoryJobStore
from telcontar.core.state.db import StateDB

logger = logging.getLogger(__name__)

_COLUMNS = (
    "job_id, kind, kb, state, done, total, params_json, checkpoint_json, result_json, "
    "error_json, created_at, started_at, ended_at"
)


def _dumps(value: Any) -> str | None:
    """JSON text of a stored value (ASCII only, so any string is storable); ``None`` stays null."""
    return None if value is None else json.dumps(value, separators=(",", ":"))


def _loads(text: str | None) -> Any:
    return None if text is None else json.loads(text)


class SqliteJobStore:
    """The jobs of one base, in its ``state.db``."""

    def __init__(self, state: StateDB) -> None:
        self._state = state

    def save(self, job: Job) -> None:
        with self._state.transaction() as conn:
            conn.execute(
                f"INSERT OR REPLACE INTO jobs({_COLUMNS}) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    job.job_id,
                    job.kind,
                    job.kb,
                    str(job.state),
                    job.done,
                    job.total,
                    _dumps(job.params),
                    _dumps(job.checkpoint),
                    _dumps(job.result),
                    _dumps(job.error),
                    job.created_at,
                    job.started_at,
                    job.ended_at,
                ),
            )

    def get(self, job_id: str) -> Job | None:
        rows = self._state.query(f"SELECT {_COLUMNS} FROM jobs WHERE job_id = ?", (job_id,))
        return _decode(rows[0]) if rows else None

    def load_unfinished(self) -> list[Job]:
        rows = self._state.query(
            f"SELECT {_COLUMNS} FROM jobs WHERE state IN ('queued', 'running', 'interrupted') "
            "ORDER BY created_at, job_id"
        )
        jobs = []
        for row in rows:
            try:
                jobs.append(_decode(row))
            except TctError:
                logger.warning("skipping a damaged job row %s", row["job_id"], exc_info=True)
        return jobs


def _decode(row: Any) -> Job:
    try:
        return Job(
            job_id=row["job_id"],
            kind=row["kind"],
            kb=row["kb"],
            params=_loads(row["params_json"]) or {},
            state=JobState(row["state"]),
            done=row["done"],
            total=row["total"],
            result=_loads(row["result_json"]),
            error=_loads(row["error_json"]),
            checkpoint=_loads(row["checkpoint_json"]),
            created_at=row["created_at"],
            started_at=row["started_at"],
            ended_at=row["ended_at"],
        )
    except (ValueError, TypeError) as exc:
        raise TctError(
            ErrorCode.internal,
            f"the stored job {row['job_id']} is damaged",
            "It can be ignored: it belongs to an operation that already ended.",
        ) from exc


class RoutingJobStore:
    """One ``JobStore`` for the whole engine: each job goes to the store of its base."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._stores: dict[str, JobStore] = {}
        self._memory = MemoryJobStore()

    def attach(self, kb_id: str, store: JobStore) -> None:
        """Send the jobs of ``kb_id`` to ``store`` from now on."""
        with self._lock:
            self._stores[kb_id] = store

    def detach(self, kb_id: str) -> None:
        """Stop routing to ``kb_id``'s store (call it before that base is closed). Idempotent."""
        with self._lock:
            self._stores.pop(kb_id, None)

    def attached(self, kb_id: str) -> bool:
        with self._lock:
            return kb_id in self._stores

    def _attached(self) -> list[JobStore]:
        with self._lock:
            return list(self._stores.values())

    def save(self, job: Job) -> None:
        with self._lock:
            store = self._stores.get(job.kb) if job.kb is not None else None
        (store or self._memory).save(job)

    def get(self, job_id: str) -> Job | None:
        for store in self._attached():
            job = store.get(job_id)
            if job is not None:
                return job
        return self._memory.get(job_id)

    def load_unfinished(self) -> list[Job]:
        """The unfinished jobs of the attached bases (jobs held in memory belong to this
        process, which is alive)."""
        return [job for store in self._attached() for job in store.load_unfinished()]
