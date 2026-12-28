"""File watching (MEC-17, part): the daemon watches each open base and reacts to changes.

``watchfiles`` closes a batch of changes after ``QUIET`` seconds without a new one, or about
``debounce`` seconds after the first. A batch marks the base dirty,
emits ``kb.dirty`` (the MCP facade turns it into a ``tct://kb/status`` update), and starts a scan
when the base allows it (``auto_scan`` in ``kb.toml``, true unless set to false). Rules that keep
this safe:

* ``.tct/`` is never watched: a scan writes there, so watching it would be a feedback loop. The
  scan reads the tree and never writes in it.
* A change that lands while a scan runs makes one more scan after it. A scan that ends with no
  change since it started clears the dirty mark.
* The watcher cannot be trusted to see everything (inotify out of watches, a Windows buffer
  overflow, a vanished folder). Any failure marks the base dirty, says so in the log and in the
  event (``reason``), and tries again a minute later.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from watchfiles import Change, awatch

from telcontar.core.engine import Engine
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.repository.ignore import README_NAME, readme_has_markers
from telcontar.core.repository.layout import Layout
from telcontar.core.tomlfile import read_toml

log = logging.getLogger(__name__)

QUIET = 0.5
"""Seconds without a change that close a batch, when ``debounce`` is not shorter. Closing a base can
wait as long."""

RETRY_AFTER = 60.0
"""Seconds before a watcher that failed is started again."""


def auto_scan_enabled(root: Path) -> bool:
    """``auto_scan`` of the base's ``kb.toml``: true unless the file says false."""
    try:
        return read_toml(Layout(root).kb_toml).get("auto_scan", True) is not False
    except OSError, TctError:
        return True


class Watchers:
    """The watchers of the open bases of one engine. ``sync`` is called often and is cheap."""

    def __init__(self, engine: Engine, debounce: float, retry_after: float = RETRY_AFTER) -> None:
        self.engine = engine
        self.debounce = debounce
        self.retry_after = retry_after
        self.dirty: set[str] = set()
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._failed_at: dict[str, float] = {}
        self._changes: dict[str, int] = {}  # a counter per base: how many batches arrived
        self._scan_started_at: dict[str, int] = {}  # the counter when the running scan started
        self._follow_up: set[str] = set()
        self._background: set[asyncio.Task[None]] = set()  # a task nobody holds can be collected
        engine.add_listener(self._on_event)

    # -- which bases are watched ------------------------------------------------------------

    def sync(self) -> None:
        open_now = {handle.kb_id: handle for handle in self.engine.open_kbs()}
        for kb_id in list(self._tasks):
            if kb_id not in open_now or self._tasks[kb_id].done():
                self._tasks.pop(kb_id).cancel()
        now = time.monotonic()
        for kb_id, handle in open_now.items():
            if kb_id in self._tasks or now - self._failed_at.get(kb_id, -1e9) < self.retry_after:
                continue
            self._tasks[kb_id] = asyncio.create_task(self._watch(kb_id, Path(handle.root)))

    async def aclose(self) -> None:
        tasks = list(self._tasks.values())
        self._tasks.clear()
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self.engine.remove_listener(self._on_event)

    # -- one base ---------------------------------------------------------------------------

    async def _watch(self, kb_id: str, root: Path) -> None:
        try:
            async for batch in awatch(
                root,
                debounce=int(self.debounce * 1000),
                step=max(1, int(min(self.debounce, QUIET) * 1000)),
                watch_filter=_keep(root),
                ignore_permission_denied=True,
            ):
                await self._changed(kb_id, root, len(batch), None)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # inotify out of watches, a buffer overflow, a gone folder ...
            log.warning("watcher of %s failed", kb_id, exc_info=True)
            self._failed_at[kb_id] = time.monotonic()
            self._tasks.pop(kb_id, None)
            await self._changed(kb_id, root, 0, f"watcher_failed: {type(exc).__name__}")

    async def _changed(self, kb_id: str, root: Path, count: int, reason: str | None) -> None:
        self._changes[kb_id] = self._changes.get(kb_id, 0) + 1
        self.dirty.add(kb_id)
        self.engine.notify("kb.dirty", kb_id, changes=count, reason=reason)
        if not auto_scan_enabled(root):
            return
        if not _holds_files(root):
            # An unmounted drive or a wiped folder looks like "everything was deleted": a scan
            # would mark every document missing. The mark stays; a person decides (tct scan).
            log.warning("no auto scan of %s: its folder is empty or gone", kb_id)
            return
        await self._scan(kb_id)

    async def _scan(self, kb_id: str) -> None:
        try:
            await self.engine.call("kb.scan", {"kb": kb_id}, actor="daemon")
        except TctError as exc:
            if exc.code == ErrorCode.job_running:
                self._follow_up.add(kb_id)  # one more scan when the running one ends
            elif exc.code != ErrorCode.kb_not_found:
                log.warning("auto scan of %s refused: %s", kb_id, exc.code)

    def _on_event(self, event: dict[str, Any]) -> None:
        """Called from the engine's loop for every event: follow the scans of the bases."""
        kb_id = event.get("kb")
        if event.get("type") != "job.state" or event.get("kind") != "scan" or kb_id is None:
            return
        state = event.get("state")
        if state == "running":
            self._scan_started_at[kb_id] = self._changes.get(kb_id, 0)
        elif state in ("succeeded", "failed", "cancelled"):
            started = self._scan_started_at.pop(kb_id, None)
            if kb_id in self._follow_up:
                self._follow_up.discard(kb_id)
                task = asyncio.get_running_loop().create_task(self._scan(kb_id))
                self._background.add(task)
                task.add_done_callback(self._background.discard)
            elif state == "succeeded" and started == self._changes.get(kb_id, 0):
                self.dirty.discard(kb_id)  # nothing changed since this scan began


def _holds_files(root: Path) -> bool:
    """Whether the base folder has anything besides its own ``.tct/``."""
    try:
        with os.scandir(root) as entries:
            return any(entry.name.casefold() != ".tct" for entry in entries)
    except OSError:
        return False


def _keep(root: Path) -> Callable[[Change, str], bool]:
    """Everything but ``.tct/`` (and the folder itself, as a path of its own)."""
    private = str(root / ".tct")

    def keep(_change: Change, path: str) -> bool:
        if path == private or path.startswith(private + ("\\" if "\\" in path else "/")):
            return False
        # the identity sheet the base maintains is not a document: its writes are not changes
        return not (
            os.path.dirname(path) == str(root)
            and os.path.basename(path).casefold() == README_NAME.casefold()
            and readme_has_markers(root)
        )

    return keep
