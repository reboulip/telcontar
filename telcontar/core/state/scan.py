"""The scanner: ``kb.scan`` as a resumable job (MEC-03, ADR-31).

One full scan walks the base, fingerprints the files, classifies them against the records, writes
the changes and records one ``scan`` event in the history. ``scan_id`` is the ``job_id``. The
phases, each durable before the next starts:

1. **walk**: ``Source.walk`` with the fresh ``.tctignore`` (ignored folders are pruned, never read).
2. **fingerprint**: a content id for every file. A file is hashed only if it is unknown, if its
   size or mtime changed, if it was marked untrusted (racy) or if it is racy now; otherwise the
   cached fingerprint of ``state.db`` is used. Cloud-only files are hashed too (the download is
   needed) unless the cache already knows them. Rows go to ``scan_work`` and ``fingerprints`` in
   batches; each batch is a checkpoint and a cancel point. A file that cannot be read goes to
   ``errors`` and its path is *protected*: it is never judged missing.
3. **classify**: the pure ``classify`` function (see ``classify.py``). The change set, with the
   ids of the documents to create, is stored in ``scan_work``; nothing else is classified later.
4. **commit**: the stored changes are written to the records, in batches inside the base's write
   lock, then the projection catches up. Every change is idempotent, so a replay after a crash
   gives the same records. From here on the job cannot be cancelled.
5. **prequalify**: a hook for the L1 pre-qualification (AD7). Nothing runs by default.
   Then the text of every content that has none in the search index is read and indexed: a document
   is found by its words from the first scan on.
6. **finish**: release the cloud copies this scan downloaded, count the result, append the one
   ``scan`` event (once: ``History.last("scan")`` says whether it exists), clear ``scan_work``.

A crash (a ``BaseException``) leaves the job ``running``; ``recover()`` makes it ``interrupted``
and ``kb.scan`` resumes it under the same id from its checkpoint: phases 1-3 start again and reuse
the hashes stored in ``scan_work``, phases 4-6 replay the stored change set and never classify
again (otherwise a ``moved`` file would read as ``unchanged``). A ``TctError`` fails the job and
leaves what was written: those documents read ``unchanged`` until the next scan (ADR-31).

``counts`` in the result are the file-axis states of *all* documents after the scan (the same
derivation ``doc.list`` uses), so an unchanged rescan reports ``unchanged = N``. The racy rule
(a file whose mtime is within 2 s of the moment it is looked at may change again without its
mtime changing) uses the wall clock through ``_wall_ns``, not the engine clock.
"""

from __future__ import annotations

import json
import logging
import time
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from telcontar.core.clock import now_iso, parse_iso
from telcontar.core.context import KbHandle
from telcontar.core.documents import ContentRepository, DocumentRepository
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.ids import content_id_from_hex, hash_stream
from telcontar.core.jobs import JobCancelled, JobContext, JobHandler
from telcontar.core.repository.base import KnowledgeBase
from telcontar.core.repository.ignore import IgnoreMatcher
from telcontar.core.repository.store import RecordKind
from telcontar.core.source import Source, SourceItem, WalkReport
from telcontar.core.state.classify import Change, Observed, Tracked, classify
from telcontar.core.state.cloud import CloudPolicy
from telcontar.core.state.status import FILE_STATES

logger = logging.getLogger(__name__)

RACY_NS = 2_000_000_000
FINGERPRINT_BATCH = 500
FINGERPRINT_BYTES = 64 * 1024 * 1024
COMMIT_BATCH = 500
PROGRESS_EVERY = 100

Hook = Callable[[str], None]

_FP = "fp"
_CHANGE = "change"
_SKIPPED = "skipped"
_PLAN = "plan"
_META = "meta"
_RELEASE = "release"
_MUST_PLAN = ("commit", "prequalify", "finish")


def _wall_ns() -> int:
    """The wall clock in nanoseconds, the scale file mtimes are on. Tests replace this."""
    return time.time_ns()


# -- the result ---------------------------------------------------------------------------------


class ScanCounts(BaseModel):
    """Documents by file-axis state after the scan, plus how many are duplicates."""

    new: int = 0
    unchanged: int = 0
    modified: int = 0
    moved: int = 0
    missing: int = 0
    ignored: int = 0
    duplicate: int = 0


class ScanSkipped(BaseModel):
    """What the walk did not visit (``special`` files count as ``unreadable``)."""

    links: int = 0
    sub_bases: int = 0
    unreadable: int = 0
    undecodable: int = 0


class ScanError(BaseModel):
    path: str
    reason: str


class ScanResult(BaseModel):
    """The result of a scan job (``job.result``)."""

    scan_id: str
    counts: ScanCounts
    hashed_files: int = 0
    hashed_bytes: int = 0
    prequalified: int = 0
    embedded_reads: int = 0
    cloud_downloaded: int = 0
    cloud_released: int = 0
    skipped: ScanSkipped = Field(default_factory=ScanSkipped)
    errors: list[ScanError] = Field(default_factory=list)
    duration_ms: int = 0


# -- the pre-qualification hook (AD7) -------------------------------------------------------------


@dataclass(frozen=True)
class PrequalContext:
    """What the pre-qualification hook gets. ``kb.state`` is caught up with the records.

    The hook runs without the write lock: take ``ctx.write_lock()`` around record writes, group
    them in ``kb.records.batch()`` and call ``kb.records.sync()``. The scanner catches the
    projection up when the hook returns. The hook must be idempotent (a crash replays it).
    """

    kb: KnowledgeBase
    source: Source
    scan_id: str
    ctx: JobContext


@dataclass(frozen=True)
class PrequalOutcome:
    prequalified: int = 0
    embedded_reads: int = 0


Prequalify = Callable[[PrequalContext], int | PrequalOutcome]


# -- the handler ---------------------------------------------------------------------------------


def scan_handler(
    lookup: Callable[[str | None], KbHandle],
    cloud: CloudPolicy,
    hook: Hook | None = None,
    prequalify: Prequalify | None = None,
    source: Callable[[KnowledgeBase], Source] | None = None,
    now_ns: Callable[[], int] | None = None,
    *,
    new_id: Callable[[], str] | None = None,
    fingerprint_batch: int = FINGERPRINT_BATCH,
    commit_batch: int = COMMIT_BATCH,
) -> JobHandler:
    """The job handler of kind ``scan``. Everything but ``lookup`` and ``cloud`` is for tests.

    ``lookup(kb_id)`` finds the open base (``Engine.resolve_kb``). ``hook(point)`` is called at
    every durable boundary (``fp_batch:<k>``, ``classify_done``, ``commit_batch:<k>``,
    ``commit_done``, ``catch_up_done``, ``prequal_done``, ``release:<path>``,
    ``history_appended``, ``result_checkpointed``, ``scan_work_cleared``); a test raises a
    ``BaseException`` from it to simulate a crash. ``source(kb)`` replaces the file system,
    ``now_ns()`` the wall clock of the racy rule and ``new_id()`` the ids of new documents.
    """

    def handler(ctx: JobContext) -> dict[str, Any]:
        kb = lookup(ctx.kb)
        if not isinstance(kb, KnowledgeBase):
            raise TctError(ErrorCode.internal, "an open base has an unexpected type")
        if kb.read_only:
            raise TctError(
                ErrorCode.kb_read_only,
                f"the base at {kb.root} is open read-only",
                "Another process may hold it, or its files come from a newer version.",
            )
        scan = _Scan(
            ctx,
            kb,
            cloud=cloud,
            hook=hook,
            prequalify=prequalify,
            source=source(kb) if source is not None else kb.source(),
            now_ns=now_ns,
            new_id=new_id or kb.new_id,
            fingerprint_batch=max(1, fingerprint_batch),
            commit_batch=max(1, commit_batch),
        )
        return scan.run()

    return handler


@dataclass
class _Fp:
    """What the fingerprint phase learned about one file (the payload of an ``fp`` row)."""

    rel: str
    size: int
    mtime_ns: int
    content_id: str | None
    hashed: bool = False
    offline: bool = False
    racy: bool = False
    error: str | None = None

    def payload(self) -> dict[str, Any]:
        return {
            "size": self.size,
            "mtime_ns": self.mtime_ns,
            "content_id": self.content_id,
            "hashed": self.hashed,
            "offline": self.offline,
            "racy": self.racy,
            "error": self.error,
        }

    @classmethod
    def from_payload(cls, rel: str, data: dict[str, Any]) -> _Fp:
        return cls(
            rel,
            int(data["size"]),
            int(data["mtime_ns"]),
            data.get("content_id"),
            bool(data.get("hashed")),
            bool(data.get("offline")),
            bool(data.get("racy")),
            data.get("error"),
        )


def _dumps(value: Any) -> str:
    return json.dumps(value, separators=(",", ":"))


def _reason(exc: BaseException) -> str:
    """Why something failed, for the user: no path, no secret."""
    if isinstance(exc, TctError):
        return str(exc.code)
    if isinstance(exc, OSError):
        return f"{type(exc).__name__}: {exc.strerror or 'could not be read'}"
    return type(exc).__name__


def _need(change: dict[str, Any], key: str) -> str:
    value = change.get(key)
    if not isinstance(value, str) or not value:
        raise TctError(ErrorCode.internal, f"the stored scan work lacks {key!r}")
    return value


def _protector(paths: set[str]) -> Callable[[str], bool]:
    """A test for "this path is at or below one of ``paths``" (``""`` stands for the whole base)."""
    if not paths:
        return lambda path: False

    def is_protected(path: str) -> bool:
        if "" in paths or path in paths:
            return True
        index = path.rfind("/")
        while index > 0:
            if path[:index] in paths:
                return True
            index = path.rfind("/", 0, index)
        return False

    return is_protected


class _Scan:
    def __init__(
        self,
        ctx: JobContext,
        kb: KnowledgeBase,
        *,
        cloud: CloudPolicy,
        hook: Hook | None,
        prequalify: Prequalify | None,
        source: Source,
        now_ns: Callable[[], int] | None,
        new_id: Callable[[], str],
        fingerprint_batch: int,
        commit_batch: int,
    ) -> None:
        self.ctx = ctx
        self.kb = kb
        self.state = kb.state
        self.scan_id = ctx.job_id
        self.actor = str(ctx.params.get("actor") or "system")
        self.cloud = cloud
        self.source = source
        self._hook = hook
        self._prequalify = prequalify
        self._now_ns = now_ns
        self._new_id = new_id
        self._fingerprint_batch = fingerprint_batch
        self._commit_batch = commit_batch
        self.docs = DocumentRepository(kb.records, clock=ctx.now)
        self.contents = ContentRepository(kb.records, clock=ctx.now)
        self.started = ""
        self.prequalified = 0
        self.embedded_reads = 0

    # -- driver ---------------------------------------------------------------------------------

    def run(self) -> dict[str, Any]:
        resume = dict(self.ctx.resume_state or {})
        phase = resume.get("phase")
        try:
            if phase == "done" and isinstance(resume.get("result"), dict):
                self._clear_work()
                return dict(resume["result"])
            if phase in _MUST_PLAN and not self._has_plan():
                phase, resume = None, {}  # the stored work is gone: start again, it is always safe
            self._drop_orphans()
            self._load_meta()
            if phase not in _MUST_PLAN:
                self._survey()
                phase, resume = "commit", {"next": 0}
            if phase == "commit":
                self._commit(int(resume.get("next") or 0))
                phase, resume = "prequalify", {}
            if phase == "prequalify":
                self._run_prequalify()
            else:
                self.prequalified = int(resume.get("prequalified") or 0)
                self.embedded_reads = int(resume.get("embedded_reads") or 0)
            self._index_text()
            return self._finish()
        except JobCancelled:
            try:
                self._clear_work()
            except TctError:
                logger.warning("could not clear the work of cancelled scan %s", self.scan_id)
            raise

    def _at(self, point: str) -> None:
        if self._hook is not None:
            self._hook(point)

    def _checkpoint(
        self,
        state: dict[str, Any],
        done: int | None = None,
        total: int | None = None,
        *,
        cancellable: bool = True,
    ) -> None:
        """Persist the resume state. Only the first three phases may be cancelled: once a record
        is written the scan must finish."""
        try:
            self.ctx.checkpoint(state, done, total)
        except JobCancelled:
            if cancellable:
                raise

    def _now(self) -> int:
        return self._now_ns() if self._now_ns is not None else _wall_ns()

    # -- scan_work -------------------------------------------------------------------------------

    def _work(self, phase: str) -> list[tuple[str, dict[str, Any]]]:
        rows = self.state.query(
            "SELECT path, payload_json FROM scan_work WHERE scan_id = ? AND phase = ? ORDER BY path",
            (self.scan_id, phase),
        )
        return [(row["path"], json.loads(row["payload_json"])) for row in rows]

    def _put_work(self, conn: Any, phase: str, rows: Iterable[tuple[str, dict[str, Any]]]) -> None:
        conn.executemany(
            "INSERT OR REPLACE INTO scan_work(scan_id, phase, path, payload_json) "
            "VALUES(?, ?, ?, ?)",
            [(self.scan_id, phase, path, _dumps(payload)) for path, payload in rows],
        )

    def _has_plan(self) -> bool:
        return bool(self._work(_PLAN))

    def _drop_orphans(self) -> None:
        """Forget the work of cancelled or failed scans: a job that is not interrupted is never
        resumed."""
        with self.state.transaction() as conn:
            conn.execute("DELETE FROM scan_work WHERE scan_id <> ?", (self.scan_id,))

    def _clear_work(self) -> None:
        with self.state.transaction() as conn:
            conn.execute("DELETE FROM scan_work WHERE scan_id = ?", (self.scan_id,))

    def _load_meta(self) -> None:
        """``started`` is set once, by the first run of this scan."""
        stored = dict(self._work(_META)).get("scan")
        if stored is None:
            stored = {"started": now_iso(self.ctx.now)}
            with self.state.transaction() as conn:
                self._put_work(conn, _META, [("scan", stored)])
        self.started = str(stored["started"])

    # -- phases 1-3: walk, fingerprint, classify ----------------------------------------------------

    def _survey(self) -> None:
        with self.ctx.write_lock():
            self.state.catch_up()  # the projection now holds every record and the current .tctignore
        report = self.source.walk(self._matcher().is_ignored)
        self._at("walk_done")
        self._checkpoint({"phase": "fingerprint", "done": 0}, 0, len(report.items))
        fingerprints = self._fingerprint(report)
        changes = self._classify(report, fingerprints)
        self._at("classify_done")
        self._checkpoint({"phase": "commit", "next": 0}, 0, len(changes))

    def _matcher(self) -> IgnoreMatcher:
        try:
            return self.kb.ignore()
        except Exception as exc:
            raise TctError(
                ErrorCode.kb_invalid,
                f".tctignore could not be read ({type(exc).__name__})",
                "Check that .tctignore is a UTF-8 text file you can read, then scan again.",
            ) from exc

    def _fingerprint(self, report: WalkReport) -> list[_Fp]:
        stored = dict(self._work(_FP))
        cache = {
            row["path"]: (row["size"], row["mtime_ns"], row["content_id"])
            for row in self.state.query("SELECT path, size, mtime_ns, content_id FROM fingerprints")
        }
        untrusted = {row["path"] for row in self.state.query("SELECT path FROM fp_untrusted")}
        tracked = {row["path"] for row in self.state.query("SELECT path FROM documents")}
        total = len(report.items)
        results: list[_Fp] = []
        pending: list[_Fp] = []
        pending_bytes = 0
        batches = 0
        for item in report.items:
            self.ctx.raise_if_cancelled()
            fp, fresh = self._observe(
                item,
                stored.get(item.rel),
                cache.get(item.rel),
                trusted=item.rel not in untrusted and item.rel in tracked,
            )
            results.append(fp)
            if fresh:
                pending.append(fp)
                pending_bytes += fp.size if fp.hashed else 0
            if len(pending) >= self._fingerprint_batch or pending_bytes >= FINGERPRINT_BYTES:
                batches += 1
                self._flush(pending)
                pending, pending_bytes = [], 0
                self._at(f"fp_batch:{batches}")
                self._checkpoint(
                    {"phase": "fingerprint", "done": len(results)}, len(results), total
                )
            elif len(results) % PROGRESS_EVERY == 0:
                self.ctx.progress(len(results), total)
        if pending:
            batches += 1
            self._flush(pending)
            self._at(f"fp_batch:{batches}")
            self._checkpoint({"phase": "fingerprint", "done": len(results)}, len(results), total)
        return results

    def _observe(
        self,
        item: SourceItem,
        stored: dict[str, Any] | None,
        cached: tuple[int, int, str | None] | None,
        *,
        trusted: bool,
    ) -> tuple[_Fp, bool]:
        """The fingerprint of one file and whether it is new (to be written to ``scan_work``)."""
        if (
            stored is not None
            and not stored.get("error")
            and stored.get("content_id")
            and (stored["size"], stored["mtime_ns"]) == (item.size, item.mtime_ns)
        ):
            earlier = _Fp.from_payload(item.rel, stored)  # hashed by an earlier run of this scan
            return earlier, False
        racy = abs(item.mtime_ns - self._now()) < RACY_NS
        if (
            trusted
            and not racy
            and cached is not None
            and cached[2]
            and (cached[0], cached[1]) == (item.size, item.mtime_ns)
        ):
            return _Fp(item.rel, item.size, item.mtime_ns, cached[2], offline=item.offline), True
        try:
            with self.source.open(item.rel) as handle:
                digest = hash_stream(handle)
        except (OSError, TctError) as exc:
            return _Fp(item.rel, item.size, item.mtime_ns, None, error=_reason(exc)), True
        return (
            _Fp(
                item.rel,
                item.size,
                item.mtime_ns,
                content_id_from_hex(digest),
                hashed=True,
                offline=item.offline,
                racy=racy,
            ),
            True,
        )

    def _flush(self, pending: list[_Fp]) -> None:
        """One transaction: the ``scan_work`` rows, the new cache entries, the racy marks."""
        hashed = [fp for fp in pending if fp.hashed and fp.error is None]
        with self.state.transaction() as conn:
            self._put_work(conn, _FP, [(fp.rel, fp.payload()) for fp in pending])
            conn.executemany(
                "INSERT OR REPLACE INTO fingerprints(path, size, mtime_ns, content_id, hashed_scan) "
                "VALUES(?, ?, ?, ?, ?)",
                [(fp.rel, fp.size, fp.mtime_ns, fp.content_id, self.scan_id) for fp in hashed],
            )
            conn.executemany(
                "INSERT OR IGNORE INTO fp_untrusted(path) VALUES(?)",
                [(fp.rel,) for fp in hashed if fp.racy],
            )
            conn.executemany(
                "DELETE FROM fp_untrusted WHERE path = ?",
                [(fp.rel,) for fp in hashed if not fp.racy],
            )

    def _classify(self, report: WalkReport, fingerprints: list[_Fp]) -> list[Change]:
        rows = self.state.query(
            "SELECT doc_id, path, content_id, missing_since, ignored FROM documents ORDER BY doc_id"
        )
        tracked = [
            Tracked(
                row["doc_id"],
                row["path"],
                row["content_id"],
                missing=row["missing_since"] is not None,
                ignored=bool(row["ignored"]),
            )
            for row in rows
        ]
        observed = [
            Observed(fp.rel, fp.content_id, fp.size)
            for fp in fingerprints
            if fp.error is None and fp.content_id
        ]
        barriers = {skip.rel for skip in report.skipped} | {
            fp.rel for fp in fingerprints if fp.error is not None
        }
        found = classify(tracked, observed, _protector(barriers))
        changes = [change for change in found if change.op != "unchanged"]
        changes = [
            replace(change, doc_id=self._new_id()) if change.op == "new" else change
            for change in changes
        ]
        self._store_plan(report, changes)
        return changes

    def _store_plan(self, report: WalkReport, changes: list[Change]) -> None:
        wanted = {
            change.content_id
            for change in changes
            if change.op in ("new", "modified")
            and change.content_id
            and self.kb.records.get(RecordKind.content, change.content_id) is None
        }
        plan = {
            "changes": len(changes),
            "records_doc": len(changes),
            "records_content": len(wanted),
        }
        with self.state.transaction() as conn:
            conn.execute(
                "DELETE FROM scan_work WHERE scan_id = ? AND phase IN (?, ?, ?)",
                (self.scan_id, _CHANGE, _SKIPPED, _PLAN),
            )
            self._put_work(
                conn,
                _CHANGE,
                [
                    (
                        f"{number:08d}",
                        {
                            "op": change.op,
                            "doc_id": change.doc_id,
                            "path": change.path,
                            "content_id": change.content_id,
                            "size": change.size,
                            "from": change.from_path,
                        },
                    )
                    for number, change in enumerate(changes)
                ],
            )
            self._put_work(
                conn,
                _SKIPPED,
                [(f"{skip.reason}|{skip.rel}", {"reason": skip.reason}) for skip in report.skipped],
            )
            self._put_work(conn, _PLAN, [("summary", plan)])

    # -- phase 4: commit ------------------------------------------------------------------------

    def _commit(self, start: int) -> None:
        changes = [payload for _path, payload in self._work(_CHANGE)]
        total = len(changes)
        index = min(start, total)
        batch = index // self._commit_batch
        while index < total:
            chunk = changes[index : index + self._commit_batch]
            with self.ctx.write_lock():
                with self.kb.records.batch():
                    for change in chunk:
                        self._apply(change)
                self.kb.records.sync()
            index += len(chunk)
            batch += 1
            self._at(f"commit_batch:{batch}")
            self.ctx.progress(index, total)
            self._checkpoint({"phase": "commit", "next": index}, index, total, cancellable=False)
        self._at("commit_done")
        with self.ctx.write_lock():
            self.state.catch_up()  # also refreshes ``ignored`` when only .tctignore changed
        self._at("catch_up_done")
        self._checkpoint({"phase": "prequalify"}, cancellable=False)

    def _apply(self, change: dict[str, Any]) -> None:
        """Write one stored change. Every branch does nothing if it was already applied."""
        op, doc_id, path = change["op"], change["doc_id"], change["path"]
        if op == "new":
            content_id = _need(change, "content_id")
            self.contents.ensure(content_id, size=int(change["size"]))
            if self.docs.get(doc_id) is None:
                self.docs.create(path, content_id, scan=self.scan_id, doc_id=doc_id)
        elif op == "modified":
            content_id = _need(change, "content_id")
            self.contents.ensure(content_id, size=int(change["size"]))
            self.docs.record_modification(doc_id, content_id, scan=self.scan_id)
        elif op == "moved":
            self.docs.record_move(doc_id, path, scan=self.scan_id)
        elif op == "present":
            self.docs.mark_present(doc_id, scan=self.scan_id)
        elif op == "missing":
            self.docs.mark_missing(doc_id, scan=self.scan_id)
        else:
            raise TctError(ErrorCode.internal, f"unknown change {op!r} in the stored scan work")

    # -- phase 5: pre-qualification (AD7) ---------------------------------------------------------

    def _run_prequalify(self) -> None:
        if self._prequalify is not None:
            raw = self._prequalify(PrequalContext(self.kb, self.source, self.scan_id, self.ctx))
            outcome = raw if isinstance(raw, PrequalOutcome) else PrequalOutcome(int(raw))
            self.prequalified = outcome.prequalified
            self.embedded_reads = outcome.embedded_reads
            with self.ctx.write_lock():
                self.state.catch_up()
        self._at("prequal_done")
        self._checkpoint(
            {
                "phase": "finish",
                "prequalified": self.prequalified,
                "embedded_reads": self.embedded_reads,
            },
            cancellable=False,
        )

    def _index_text(self) -> None:
        """Read and index the texts that are not in the search index yet. Replayable: an indexed
        content is not selected again. A file that is only in the cloud is left alone, unless this
        scan had to download it. A cancel stops the reading; the next scan goes on."""
        from telcontar.core.extraction.fragments import content_fragments

        away = {p for p, fp in self._work(_FP) if fp.get("offline") and not fp.get("hashed")}
        paths: dict[str, list[str]] = {}
        for row in self.state.query(
            "SELECT d.content_id, d.path FROM documents d JOIN contents c USING(content_id) "
            "WHERE d.missing_since IS NULL AND d.ignored = 0 AND d.trashed = 0 "
            "AND c.failed_reason IS NULL "
            "AND NOT EXISTS (SELECT 1 FROM meta WHERE key = 'sf:' || d.content_id)"
        ):
            paths.setdefault(row["content_id"], []).append(row["path"])
        wanted = sorted(content for content, where in paths.items() if not away & set(where))
        for done, content_id in enumerate(wanted):
            try:
                self.ctx.raise_if_cancelled()
            except JobCancelled:
                return
            content_fragments(self.kb, content_id, self.ctx.write_lock())
            self.ctx.progress(done + 1, len(wanted))
        self._at("index_done")

    # -- phase 6: finish ------------------------------------------------------------------------

    def _finish(self) -> dict[str, Any]:
        self._release_cloud()
        counts = self._counts()
        stats = self._stats()
        finished = now_iso(self.ctx.now)
        self._append_history(counts, stats, finished)
        result = ScanResult(
            scan_id=self.scan_id,
            counts=counts,
            hashed_files=stats["hashed_files"],
            hashed_bytes=stats["hashed_bytes"],
            prequalified=self.prequalified,
            embedded_reads=self.embedded_reads,
            cloud_downloaded=stats["cloud_downloaded"],
            cloud_released=stats["cloud_released"],
            skipped=stats["skipped"],
            errors=stats["errors"],
            duration_ms=_elapsed_ms(self.started, finished),
        ).model_dump(mode="json")
        self._checkpoint({"phase": "done", "result": result}, cancellable=False)
        self._at("result_checkpointed")
        self._prune_and_clear()
        self._at("scan_work_cleared")
        return result

    def _release_cloud(self) -> None:
        """Give back the local copy of every file this scan had to download, if it did not change
        since it was hashed. A failure is recorded, never raised."""
        recorded = {path for path, _payload in self._work(_RELEASE)}
        for path, payload in self._work(_FP):
            if path in recorded or not (payload.get("offline") and payload.get("hashed")):
                continue
            if payload.get("error"):
                continue
            outcome = self._release_one(path, payload)
            with self.state.transaction() as conn:
                self._put_work(conn, _RELEASE, [(path, outcome)])
            self._at(f"release:{path}")

    def _release_one(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            now = self.source.stat(path)
        except OSError, TctError:
            return {"status": "skipped", "reason": "gone"}
        if (now.size, now.mtime_ns) != (payload["size"], payload["mtime_ns"]):
            return {"status": "skipped", "reason": "changed"}
        try:
            self.cloud.release(Path(self.source.root) / now.rel)
        except Exception as exc:
            return {"status": "failed", "reason": _reason(exc)}
        return {"status": "released"}

    def _counts(self) -> ScanCounts:
        rows = self.state.documents_with_state(self.scan_id)
        by_state = Counter(row["state"] for row in rows)
        counts = {name: by_state.get(name, 0) for name in FILE_STATES}
        return ScanCounts(**counts, duplicate=sum(1 for row in rows if row["duplicate"]))

    def _stats(self) -> dict[str, Any]:
        hashed_files = hashed_bytes = downloaded = 0
        errors: list[ScanError] = []
        for path, payload in self._work(_FP):
            if payload.get("error"):
                errors.append(ScanError(path=path, reason=str(payload["error"])))
            elif payload.get("hashed"):
                hashed_files += 1
                hashed_bytes += int(payload["size"])
                downloaded += 1 if payload.get("offline") else 0
        skipped: Counter[str] = Counter()
        for key, payload in self._work(_SKIPPED):
            reason = str(payload["reason"])
            skipped[reason] += 1
            if reason == "unreadable":
                errors.append(ScanError(path=key.partition("|")[2], reason="unreadable"))
        released = 0
        for path, payload in self._work(_RELEASE):
            if payload["status"] == "released":
                released += 1
            elif payload["status"] == "failed":
                errors.append(
                    ScanError(path=path, reason=f"cloud release failed: {payload['reason']}")
                )
        errors.sort(key=lambda error: (error.path, error.reason))
        return {
            "hashed_files": hashed_files,
            "hashed_bytes": hashed_bytes,
            "cloud_downloaded": downloaded,
            "cloud_released": released,
            "skipped": ScanSkipped(
                links=skipped["link"],
                sub_bases=skipped["sub_base"],
                unreadable=skipped["unreadable"] + skipped["special"],
                undecodable=skipped["undecodable"],
            ),
            "errors": errors,
        }

    def _append_history(self, counts: ScanCounts, stats: dict[str, Any], finished: str) -> None:
        """The one ``scan`` event. Skipped if a previous run of this scan already wrote it."""
        last = self.kb.history.last("scan")
        if last is not None and last.data.get("scan_id") == self.scan_id:
            return
        plan = dict(self._work(_PLAN)).get("summary", {})
        total = sum(getattr(counts, name) for name in FILE_STATES)
        with self.ctx.write_lock():
            self.kb.history.append(
                "scan",
                actor=self.actor,
                summary=(
                    f"Scan completed: {total} documents, {counts.new} new, "
                    f"{counts.modified} modified, {counts.moved} moved, {counts.missing} missing"
                ),
                data={
                    "scan_id": self.scan_id,
                    "job_id": self.scan_id,
                    "status": "completed",
                    "started": self.started,
                    "finished": finished,
                    "counts": counts.model_dump(),
                    "hashed": {"files": stats["hashed_files"], "bytes": stats["hashed_bytes"]},
                    "records": {
                        "doc": int(plan.get("records_doc", 0)),
                        "content": int(plan.get("records_content", 0)),
                    },
                },
            )
        self._at("history_appended")

    def _prune_and_clear(self) -> None:
        """Forget the cache entries of paths nobody tracks any more (but not of unreadable places),
        then the work of this scan. A tracked path keeps its entry even when it is ignored or
        missing, so un-ignoring a folder does not mean hashing it again."""
        seen = {path for path, _payload in self._work(_FP)}
        seen.update(row["path"] for row in self.state.query("SELECT path FROM documents"))
        barriers = {key.partition("|")[2] for key, _p in self._work(_SKIPPED)} | {
            path for path, payload in self._work(_FP) if payload.get("error")
        }
        protected = _protector(barriers)
        stale = [
            (row["path"],)
            for row in self.state.query("SELECT path FROM fingerprints")
            if row["path"] not in seen and not protected(row["path"])
        ]
        with self.state.transaction() as conn:
            conn.executemany("DELETE FROM fingerprints WHERE path = ?", stale)
            conn.executemany("DELETE FROM fp_untrusted WHERE path = ?", stale)
            conn.execute("DELETE FROM scan_work WHERE scan_id = ?", (self.scan_id,))


def _elapsed_ms(started: str, finished: str) -> int:
    try:
        return max(0, int((parse_iso(finished) - parse_iso(started)).total_seconds() * 1000))
    except TctError:
        return 0
