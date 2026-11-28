"""Toy core: one SQLite writer thread, checkpointed jobs, change events."""

from __future__ import annotations

import asyncio
import sqlite3
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from protocol import RpcError

Listener = Callable[[dict[str, Any]], None]

SCHEMA = """
CREATE TABLE IF NOT EXISTS notes (
  id INTEGER PRIMARY KEY AUTOINCREMENT, writer TEXT NOT NULL, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS jobs (
  job_id TEXT PRIMARY KEY, state TEXT NOT NULL, done INTEGER NOT NULL, total INTEGER NOT NULL,
  step_ms INTEGER NOT NULL, resumable INTEGER NOT NULL, resumed INTEGER NOT NULL DEFAULT 0,
  reason TEXT NOT NULL DEFAULT '');
"""


class Core:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self._writer = ThreadPoolExecutor(max_workers=1, thread_name_prefix="sqlite-writer")
        self._conn: sqlite3.Connection | None = None
        self._jobs: dict[str, asyncio.Task[None]] = {}
        self.listeners: set[Listener] = set()

    async def _db(self, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        """Run one statement in its own transaction on the single writer thread."""

        def run() -> list[dict[str, Any]]:
            assert self._conn is not None
            with self._conn:
                return [dict(row) for row in self._conn.execute(sql, params).fetchall()]

        return await asyncio.get_running_loop().run_in_executor(self._writer, run)

    async def open(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)

        def run() -> None:
            self._conn = sqlite3.connect(self.db_path)
            self._conn.row_factory = sqlite3.Row
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.executescript(SCHEMA)

        await asyncio.get_running_loop().run_in_executor(self._writer, run)
        await self._recover()

    async def _recover(self) -> None:
        for job in await self._db("SELECT * FROM jobs WHERE state = 'running'"):
            if job["resumable"]:
                await self._db(
                    "UPDATE jobs SET resumed = resumed + 1 WHERE job_id = ?", (job["job_id"],)
                )
                self._spawn(job["job_id"])
            else:
                await self._db(
                    "UPDATE jobs SET state = 'failed', reason = ? WHERE job_id = ?",
                    ("the daemon stopped before the job finished", job["job_id"]),
                )

    @property
    def active_jobs(self) -> int:
        return len(self._jobs)

    async def close(self) -> None:
        """Interrupt jobs (their rows stay 'running' = resume point) and checkpoint SQLite."""
        tasks = list(self._jobs.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

        def run() -> None:
            if self._conn is not None:
                self._conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                self._conn.close()
                self._conn = None

        await asyncio.get_running_loop().run_in_executor(self._writer, run)
        self._writer.shutdown()

    def _emit(self, event: dict[str, Any]) -> None:
        for listener in list(self.listeners):
            listener(event)

    def _spawn(self, job_id: str) -> None:
        task = asyncio.create_task(self._run_job(job_id))
        self._jobs[job_id] = task
        task.add_done_callback(lambda _: self._jobs.pop(job_id, None))

    async def _run_job(self, job_id: str) -> None:
        job = await self.job_status(job_id)
        for done in range(job["done"] + 1, job["total"] + 1):
            await asyncio.sleep(job["step_ms"] / 1000)
            await self._db("UPDATE jobs SET done = ? WHERE job_id = ?", (done, job_id))
            self._emit({"type": "job.progress", "job_id": job_id, "done": done})
        await self._db("UPDATE jobs SET state = 'done' WHERE job_id = ?", (job_id,))
        self._emit({"type": "job.state", "job_id": job_id, "state": "done"})

    async def job_status(self, job_id: str) -> dict[str, Any]:
        rows = await self._db("SELECT * FROM jobs WHERE job_id = ?", (job_id,))
        if not rows:
            raise RpcError("not_supported", f"unknown job {job_id}", "list jobs first")
        return rows[0]

    async def dispatch(self, method: str, params: dict[str, Any]) -> Any:
        if params.get("kb", "default") != "default":
            raise RpcError("kb_not_found", f"unknown base {params['kb']}", "use 'default'")
        match method:
            case "rpc.ping":
                return {"pong": True}
            case "kb.status":
                [row] = await self._db(
                    "SELECT COUNT(*) AS notes, COUNT(DISTINCT writer) AS writers FROM notes"
                )
                return row | {"active_jobs": self.active_jobs}
            case "kb.insert":
                await self._db(
                    "INSERT INTO notes (writer, value) VALUES (?, ?)",
                    (str(params["writer"]), str(params["value"])),
                )
                return {"ok": True}
            case "job.start":
                job_id = uuid.uuid4().hex[:12]
                await self._db(
                    "INSERT INTO jobs (job_id, state, done, total, step_ms, resumable) "
                    "VALUES (?, 'running', 0, ?, ?, ?)",
                    (
                        job_id,
                        int(params.get("steps", 10)),
                        int(params.get("step_ms", 100)),
                        int(bool(params.get("resumable", True))),
                    ),
                )
                self._spawn(job_id)
                return {"job_id": job_id}
            case "job.status":
                return await self.job_status(params["job_id"])
            case "job.cancel":
                job_id = params["job_id"]
                await self.job_status(job_id)
                if task := self._jobs.get(job_id):
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
                    await self._db(
                        "UPDATE jobs SET state = 'cancelled' WHERE job_id = ?", (job_id,)
                    )
                    self._emit({"type": "job.state", "job_id": job_id, "state": "cancelled"})
                return await self.job_status(job_id)
            case _:
                raise RpcError("not_supported", f"unknown method {method}")
