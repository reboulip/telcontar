"""Apply an approved plan, one operation at a time, with a journal that can undo it.

The job holds the base write lock for the whole run, so a scan cannot walk while files move.
Each operation does, in this order:

1. append a ``begin`` line to ``.tct/journal/undo/<plan_id>.jsonl`` (fsynced);
2. act on the file system (``fsops``: it never overwrites and never deletes);
3. re-home the records (the checksum stays the identity of a document);
4. append a ``done``, ``skipped`` or ``failed`` line. The next ``begin`` fsyncs it too: a power cut
   loses at most the last one, and its ``begin`` is then reconciled like after a crash.

The journal is the source of truth for continuing and for undoing. After a crash, a ``begin``
with no end is reconciled from the disk: the target is there and the source is gone means it was
done, the source is there and the target is not means it runs again. A plan applied twice does
nothing the second time; a partly applied plan continues where it stopped (a failed operation is
retried).

Trash: a file goes to ``.tct/bin/<plan_id>/<its path>``; ``manifest.json`` of that batch is rewritten
from the journal. Re-homing a trashed document marks it missing and ``trashed``.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from pathlib import Path, PurePosixPath
from typing import Any, BinaryIO

from telcontar.core import taxonomy
from telcontar.core.clock import to_iso
from telcontar.core.documents import DocumentRepository
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.ids import hash_stream
from telcontar.core.jobs import JobContext, JobHandler
from telcontar.core.plans import fsops
from telcontar.core.plans.model import NOTES_PREFIX, Plan, PlanState, PlanStore
from telcontar.core.repository import bin as trash
from telcontar.core.repository.base import KnowledgeBase, refusal
from telcontar.core.repository.layout import Layout
from telcontar.core.safety.collisions import collision_key, free_path, is_taken
from telcontar.core.safety.confinement import confine

Hook = Callable[[str], None]
KIND = "plan_apply"
TERMINAL = ("done", "skipped", "failed")


class Journal:
    """The undo journal of one plan: one JSON line per step. The file stays open until ``close``:
    on Windows each opening costs an antivirus scan."""

    def __init__(self, layout: Layout, plan_id: str, clock: Callable[[], Any]) -> None:
        self.path = layout.journal / "undo" / f"{plan_id}.jsonl"
        self._clock = clock
        self._file: BinaryIO | None = None

    def append(self, **line: Any) -> dict[str, Any]:
        entry = {"v": 1, "at": to_iso(self._clock()), **line}
        data = (json.dumps(entry, ensure_ascii=False, separators=(",", ":")) + "\n").encode()
        if self._file is None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self._file = self.path.open("ab")
        self._file.write(data)
        self._file.flush()
        if line["step"] not in TERMINAL:
            os.fsync(self._file.fileno())
        return entry

    def close(self) -> None:
        if self._file is not None:
            handle, self._file = self._file, None
            with handle:
                os.fsync(handle.fileno())

    def lines(self) -> list[dict[str, Any]]:
        try:
            raw = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return []
        found = []
        for text in raw.splitlines():
            try:
                found.append(json.loads(text))
            except ValueError:  # a torn last line after a crash
                continue
        return found

    def latest(self) -> dict[int, dict[str, Any]]:
        """The last line of each operation."""
        return {int(line["seq"]): line for line in self.lines()}


def rel_path(root: Path, rel: str) -> Path:
    """``root`` plus a base-relative path that came from a plan, a journal or a trash manifest.
    Those files can be edited or synced from elsewhere, so a path that climbs out is refused."""
    parts = rel.split("/")
    if not rel or rel.startswith("/") or ".." in parts or ":" in parts[0] or "" in parts:
        raise TctError(
            ErrorCode.path_outside_base, f"{rel!r} is not a path inside the base", "Check the file."
        )
    return root.joinpath(*parts)


def parent_of(rel: str) -> str:
    parent = PurePosixPath(rel).parent.as_posix()
    return "" if parent == "." else parent


def content_id_of(path: Path) -> str:
    with path.open("rb") as stream:
        return f"sha256:{hash_stream(stream)}"


class Tree:
    """The live documents of a base by id and by path, kept in step while files move."""

    def __init__(self, docs: DocumentRepository) -> None:
        self.docs = docs
        self.path_of: dict[str, str] = {}
        self.by_path: dict[str, str] = {}
        self.content_of: dict[str, str] = {}
        for doc_id, doc in docs.all():
            if doc.missing is None:
                self.path_of[doc_id] = doc.path
                self.by_path[doc.path] = doc_id
                self.content_of[doc_id] = doc.content_id

    def under(self, rel: str) -> list[str]:
        prefix = rel + "/"
        return sorted(d for d, p in self.path_of.items() if p.startswith(prefix))

    def moved(self, doc_ids: list[str], old: str, new: str, scan: str) -> None:
        """Re-home ``doc_ids`` after ``old`` became ``new`` (a file or a whole folder)."""
        for doc_id in doc_ids:
            current = self.path_of[doc_id]
            target = new + current[len(old) :]
            self.docs.record_move(doc_id, target, scan=scan)
            del self.by_path[current]
            self.path_of[doc_id] = target
            self.by_path[target] = doc_id

    def trashed(self, doc_ids: list[str], scan: str) -> None:
        for doc_id in doc_ids:
            self.docs.mark_missing(doc_id, scan=scan)
            self.docs.set_marker(doc_id, "trashed", True)
            self.by_path.pop(self.path_of.pop(doc_id), None)

    def restored(self, doc_id: str, path: str, scan: str) -> None:
        self.docs.set_marker(doc_id, "trashed", False)
        self.docs.mark_present(doc_id, scan=scan)
        self.docs.record_move(doc_id, path, scan=scan)
        self.path_of[doc_id] = path
        self.by_path[path] = doc_id


RUNNABLE = frozenset(
    {PlanState.approved, PlanState.applying, PlanState.partially_applied, PlanState.failed}
)


def apply_handler(lookup: Callable[[str | None], Any], hook: Hook | None = None) -> JobHandler:
    """The job handler of kind ``plan_apply``. ``hook(point)`` is called at ``begin:<seq>``,
    ``act:<seq>`` and ``done:<seq>``; a test raises from it to simulate a crash."""

    def handler(ctx: JobContext) -> dict[str, Any]:
        kb = lookup(ctx.kb)
        if not isinstance(kb, KnowledgeBase):
            raise TctError(ErrorCode.internal, "an open base has an unexpected type")
        store = PlanStore(kb.layout)
        with ctx.write_lock():
            # read the plan under the lock: an edit made after the approval cancels it
            plan = store.get(str(ctx.params["plan_id"]))
            if plan.state is PlanState.applied:
                return {"plan_id": plan.plan_id, "state": plan.state.value}
            approved = plan.approval is not None and plan.approval.get("revision") == plan.revision
            if not approved or plan.state not in RUNNABLE:
                raise plan._not_approved("not_approved", "Preview and approve the plan again.")
            run = _Run(kb, store, plan, str(ctx.params.get("actor", "system")), ctx, hook)
            return run.run()

    return handler


class _Run:
    def __init__(
        self,
        kb: KnowledgeBase,
        store: PlanStore,
        plan: Plan,
        actor: str,
        ctx: JobContext,
        hook: Hook | None,
    ) -> None:
        self.kb, self.store, self.plan, self.actor, self.ctx, self.hook = (
            kb,
            store,
            plan,
            actor,
            ctx,
            hook,
        )
        self.root = kb.root
        self.journal = Journal(kb.layout, plan.plan_id, kb.clock)
        self.docs = DocumentRepository(kb.records, clock=kb.clock)
        self.tree = Tree(self.docs)
        self.batch = kb.layout.bin / plan.batch_name

    # -- the run ----------------------------------------------------------------------------

    def run(self) -> dict[str, Any]:
        plan = self.plan
        plan.state = PlanState.applying
        plan.apply = {"job_id": self.ctx.job_id, "started_at": to_iso(self.kb.clock())}
        self.store.save(plan)
        prior = self.journal.latest()
        results: list[dict[str, Any]] = []
        try:
            for seq, op in enumerate(plan.ops):
                self.ctx.raise_if_cancelled()
                line = prior.get(seq)
                if line is None or line["step"] == "failed":
                    done = self._execute(seq, op, None)
                elif line["step"] == "begin":
                    done = self._execute(seq, op, line)
                else:
                    done = line
                results.append(done)
                self.ctx.progress(seq + 1, len(plan.ops))
        finally:
            self.journal.close()
            self.kb.records.sync()
            self.kb.state.catch_up()
            self.write_manifest()
        counts = {
            "done": sum(r["step"] == "done" for r in results),
            "skipped": sum(r["step"] == "skipped" for r in results),
            "failed": sum(r["step"] == "failed" for r in results),
        }
        if counts["failed"]:
            plan.state = PlanState.partially_applied if counts["done"] else PlanState.failed
        else:
            plan.state = PlanState.applied
        plan.apply = {**(plan.apply or {}), "ended_at": to_iso(self.kb.clock()), "counts": counts}
        self.store.save(plan)
        if plan.taxonomy_version and counts["done"]:
            at = to_iso(self.kb.clock())
            if taxonomy.mark_applied(self.kb.layout, plan.taxonomy_version, plan.plan_id, at):
                self.kb.history.append(
                    "taxonomy.applied",
                    actor=self.actor,
                    summary=f"taxonomy v{plan.taxonomy_version} applied",
                    data={"version": plan.taxonomy_version, "plan_id": plan.plan_id},
                )
        self.kb.history.append(
            "plan.applied",
            actor=self.actor,
            summary=f"plan {plan.plan_id}: {counts['done']} done, {counts['skipped']} skipped, "
            f"{counts['failed']} failed",
            data={"plan_id": plan.plan_id, "counts": counts, "state": plan.state.value},
        )
        return {
            "plan_id": plan.plan_id,
            "state": plan.state.value,
            "counts": counts,
            "changes": [_change(r) for r in results],
        }

    def point(self, name: str) -> None:
        if self.hook is not None:
            self.hook(name)

    def write_manifest(self) -> None:
        entries = [
            {
                "original": line["from"],
                "stored": line["to"].removeprefix(f".tct/bin/{self.plan.batch_name}/"),
                "content_id": line.get("content_id"),
                "why": line.get("reason", ""),
                "doc_id": (line.get("doc_ids") or [None])[0] if line.get("kind") == "doc" else None,
                "doc_paths": line.get("doc_paths") or {},
            }
            for line in self.journal.latest().values()
            if line.get("op") == "trash" and line["step"] == "done"
        ]
        if entries and self.batch.is_dir():
            trash.write_manifest(
                self.batch,
                reason="plan",
                at=to_iso(self.kb.clock()),
                entries=entries,
                plan_id=self.plan.plan_id,
            )

    # -- one operation ----------------------------------------------------------------------

    def _execute(self, seq: int, op: Any, begun: dict[str, Any] | None) -> dict[str, Any]:
        try:
            if begun is not None and (settled := self._reconcile(seq, op, begun)) is not None:
                return settled
            return getattr(self, f"_{op.op}")(seq, op)
        except TctError as exc:
            reason = (exc.data or {}).get("reason", exc.code)
            return self.journal.append(
                seq=seq, step="failed", op=op.op, reason=reason, detail=exc.message
            )
        except FileExistsError:
            return self.journal.append(seq=seq, step="failed", op=op.op, reason="name_collision")
        except OSError as exc:  # a locked Office file, a permission error, a full disk
            if (refused := refusal(self.root, exc)) is not None:
                return self.journal.append(
                    seq=seq,
                    step="failed",
                    op=op.op,
                    reason=refused.code,
                    detail=refused.message,
                )
            return self.journal.append(
                seq=seq,
                step="failed",
                op=op.op,
                reason="os_error",
                detail=f"{type(exc).__name__}: {exc.strerror}",
            )

    def _end(self, seq: int, step: str, op: Any, **info: Any) -> dict[str, Any]:
        self.kb.records.flush()
        line = self.journal.append(seq=seq, step=step, op=op.op, **info)
        self.point(f"done:{seq}")
        return line

    def _begin(self, seq: int, op: Any, **info: Any) -> None:
        self.journal.append(seq=seq, step="begin", op=op.op, **info)
        self.point(f"begin:{seq}")

    def _reconcile(self, seq: int, op: Any, begun: dict[str, Any]) -> dict[str, Any] | None:
        """Settle an operation a crash left half done, from what is on the disk."""
        src, dst = begun.get("from"), begun.get("to")
        if op.op in ("move", "rename", "archive", "trash") and src and dst:
            moved = os.path.lexists(rel_path(self.root, dst))
            home = os.path.lexists(rel_path(self.root, src))
            if moved and not home:
                self._rehome(op.op, begun)
                return self._end(
                    seq,
                    "done",
                    op,
                    **{k: v for k, v in begun.items() if k not in ("step", "at", "v", "seq", "op")},
                )
            if home and not moved:
                return None  # it did not run: run it again
            return self.journal.append(
                seq=seq,
                step="failed",
                op=op.op,
                reason="crash_unknown",
                detail="both or neither exist",
            )
        if op.op == "mkdir" and dst and rel_path(self.root, dst).is_dir():
            return self._end(seq, "done", op, to=dst, created_dirs=begun.get("created_dirs", []))
        if op.op == "write_file" and dst:
            target = rel_path(self.root, dst)
            if target.is_file() and target.read_bytes() == op.content.encode("utf-8"):
                return self._end(
                    seq, "done", op, to=dst, created_dirs=begun.get("created_dirs", [])
                )
            return self.journal.append(seq=seq, step="failed", op=op.op, reason="name_collision")
        return None

    def _rehome(self, kind: str, line: dict[str, Any]) -> None:
        """Make the records agree with a move that is done on disk (safe to repeat)."""
        ids = list(line.get("doc_ids") or [])
        scan = self.plan.plan_id
        if kind == "trash":
            live = [d for d in ids if d in self.tree.path_of]
            self.tree.trashed(live, scan)
            for doc_id in set(ids) - set(live):  # the crash came after mark_missing
                self.docs.set_marker(doc_id, "trashed", True)
            return
        old = line["from"]
        todo = [
            d
            for d in ids
            if (cur := self.tree.path_of.get(d)) is not None
            and (cur == old or cur.startswith(old + "/"))
        ]
        self.tree.moved(todo, old, line["to"], scan)

    # -- resolving what an operation names --------------------------------------------------

    def _target(self, op: Any) -> tuple[str, str, list[str]]:
        """``(rel, kind, doc_ids)``: ``kind`` is ``doc``, ``dir`` or ``file``."""
        if getattr(op, "doc", None) is not None:
            doc_id = op.doc.upper()
            if doc_id not in self.tree.path_of:
                raise TctError(
                    ErrorCode.invalid_argument,
                    f"no live document {op.doc!r}",
                    "",
                    {"reason": "source_missing"},
                )
            return self.tree.path_of[doc_id], "doc", [doc_id]
        rel = confine(self.root, op.path).rel
        if rel in self.tree.by_path:
            return rel, "doc", [self.tree.by_path[rel]]
        absolute = rel_path(self.root, rel)
        if absolute.is_dir() and not absolute.is_symlink():
            return rel, "dir", self.tree.under(rel)
        if os.path.lexists(absolute):
            return rel, "file", []
        raise TctError(
            ErrorCode.invalid_argument, f"nothing is at {rel!r}", "", {"reason": "source_missing"}
        )

    def _present(self, rel: str) -> bool:
        return os.path.lexists(rel_path(self.root, rel))

    # -- the operations ---------------------------------------------------------------------

    def _move(self, seq: int, op: Any) -> dict[str, Any]:
        return self._transfer(seq, op, op.dest_dir)

    def _archive(self, seq: int, op: Any) -> dict[str, Any]:
        return self._transfer(seq, op, op.dest)

    def _rename(self, seq: int, op: Any) -> dict[str, Any]:
        return self._transfer(seq, op, None)

    def _transfer(self, seq: int, op: Any, folder: str | None) -> dict[str, Any]:
        src, kind, ids = self._target(op)
        if folder is None:  # rename
            if op.new_name in ("", ".", "..") or "/" in op.new_name or "\\" in op.new_name:
                raise TctError(ErrorCode.invalid_argument, f"{op.new_name!r} is not a bare name")
            dest_folder, name = parent_of(src), op.new_name
        else:
            dest_folder, name = confine(self.root, folder).rel, PurePosixPath(src).name
            if dest_folder == src or dest_folder.startswith(src + "/"):
                raise TctError(
                    ErrorCode.invalid_argument,
                    "a folder cannot go into itself",
                    "",
                    {"reason": "invalid_target"},
                )
        wanted = f"{dest_folder}/{name}" if dest_folder else name
        dest = wanted
        info = {"kind": kind, "doc_ids": ids}
        if dest == src:
            return self._end(seq, "skipped", op, **info, **{"from": src}, reason="unchanged")
        absolute = rel_path(self.root, dest)
        if collision_key(dest) != collision_key(src) and is_taken(absolute):
            if op.on_collision == "skip":
                return self._end(
                    seq, "skipped", op, **info, **{"from": src}, to=dest, reason="name_collision"
                )
            if op.on_collision == "fail":
                raise TctError(
                    ErrorCode.path_exists, f"{dest!r} is taken", "", {"reason": "name_collision"}
                )
            absolute = free_path(absolute, is_dir=kind == "dir")
            dest = absolute.relative_to(self.root).as_posix()
        created = fsops.missing_dirs(absolute.parent, self.root)
        self._begin(
            seq, op, **info, **{"from": src}, to=dest, created_dirs=_rels(self.root, created)
        )
        fsops.make_dirs(absolute.parent, self.root)
        self.point(f"act:{seq}")
        fsops.move_no_clobber(rel_path(self.root, src), absolute)
        self.tree.moved(ids, src, dest, self.plan.plan_id)
        return self._end(
            seq, "done", op, **info, **{"from": src}, to=dest,
            created_dirs=_rels(self.root, created), reason="name_collision" if dest != wanted else "",
        )  # fmt: skip

    def _mkdir(self, seq: int, op: Any) -> dict[str, Any]:
        rel = confine(self.root, op.path).rel
        absolute = rel_path(self.root, rel)
        if os.path.lexists(absolute):
            if absolute.is_dir():
                return self._end(seq, "skipped", op, to=rel, reason="exists")
            raise TctError(
                ErrorCode.path_exists, f"{rel!r} is a file", "", {"reason": "name_collision"}
            )
        created = fsops.missing_dirs(absolute, self.root)
        self._begin(seq, op, to=rel, created_dirs=_rels(self.root, created))
        fsops.make_dirs(absolute, self.root)
        return self._end(seq, "done", op, to=rel, created_dirs=_rels(self.root, created))

    def _trash(self, seq: int, op: Any) -> dict[str, Any]:
        src, kind, ids = self._target(op)
        absolute = rel_path(self.root, src)
        for doc_id in ids:  # never trash a file that changed since the last scan
            file = rel_path(self.root, self.tree.path_of[doc_id])
            if not file.is_file() or content_id_of(file) != self.tree.content_of[doc_id]:
                raise TctError(
                    ErrorCode.invalid_argument,
                    f"{src!r} changed since the last scan",
                    "Scan, then plan again.",
                    {"reason": "content_changed"},
                )
        stored = free_path(self.batch / src, is_dir=kind == "dir")
        shown = stored.relative_to(self.root).as_posix()
        content = self.tree.content_of.get(ids[0]) if kind == "doc" else None
        info = {
            "kind": kind,
            "doc_ids": ids,
            "doc_paths": {d: self.tree.path_of[d] for d in ids},
            "content_id": content,
            "reason": op.reason,
        }
        self._begin(seq, op, **info, **{"from": src}, to=shown, batch=self.plan.batch_name)
        fsops.make_dirs(stored.parent, self.kb.layout.tct)
        self.point(f"act:{seq}")
        fsops.move_no_clobber(absolute, stored)
        self.tree.trashed(ids, self.plan.plan_id)
        return self._end(
            seq, "done", op, **info, **{"from": src}, to=shown, batch=self.plan.batch_name
        )

    def _quarantine(self, seq: int, op: Any) -> dict[str, Any]:
        doc = self.docs.get(op.doc.upper())
        if doc is None or doc.missing is not None:
            raise TctError(
                ErrorCode.invalid_argument,
                f"no live document {op.doc!r}",
                "",
                {"reason": "source_missing"},
            )
        if doc.markers.quarantined:
            return self._end(
                seq, "skipped", op, doc_ids=[op.doc.upper()], reason="already_quarantined"
            )
        self._begin(seq, op, doc_ids=[op.doc.upper()], prev=False)
        self.docs.set_marker(op.doc.upper(), "quarantined", True)
        return self._end(seq, "done", op, doc_ids=[op.doc.upper()], prev=False, reason=op.reason)

    def _write_file(self, seq: int, op: Any) -> dict[str, Any]:
        reserved = op.path.replace("\\", "/").startswith(NOTES_PREFIX)
        rel = confine(self.root, op.path, allow_reserved=reserved).rel
        absolute = rel_path(self.root, rel)
        if is_taken(absolute):
            raise TctError(
                ErrorCode.path_exists, f"{rel!r} is taken", "", {"reason": "name_collision"}
            )
        created = fsops.missing_dirs(absolute.parent, self.root)
        self._begin(seq, op, to=rel, created_dirs=_rels(self.root, created))
        fsops.make_dirs(absolute.parent, self.root)
        fsops.write_new(absolute, op.content.encode("utf-8"))
        return self._end(seq, "done", op, to=rel, created_dirs=_rels(self.root, created))

    def _proposed(self, doc_id: str, category: str) -> dict[str, Any]:
        """What the placement run of this plan said, when it said the same category."""
        if not self.plan.placement_run:
            return {}
        rows = self.kb.state.query(
            "SELECT confidence, stage, producer FROM placement_item "
            "WHERE run_id = ? AND doc_id = ? AND category = ?",
            (self.plan.placement_run, doc_id, category),
        )
        return {k: v for k, v in dict(rows[0]).items() if v is not None} if rows else {}

    def _set_category(self, seq: int, op: Any) -> dict[str, Any]:
        doc_id = op.doc.upper()
        if doc_id not in self.tree.path_of:
            raise TctError(
                ErrorCode.invalid_argument,
                f"no live document {op.doc!r}",
                "",
                {"reason": "source_missing"},
            )
        prev = self.kb.records.get("placement", doc_id)
        self._begin(seq, op, doc_ids=[doc_id], prev=prev)
        kept = dict(prev or {})
        same = kept.get("category") == op.category
        if not same:  # they spoke about another category
            for key in ("confidence", "stage", "producer", "evidence"):
                kept.pop(key, None)
        # What the user chose stays theirs: the run that carried it does not sign over it.
        said = {} if same and kept.get("stage") == "human" else self._proposed(doc_id, op.category)
        self.kb.records.upsert(
            "placement",
            doc_id,
            {
                **kept,
                **said,
                "category": op.category,
                "taxonomy_version": self.plan.taxonomy_version,
                "status": "applied",
                "plan_id": self.plan.plan_id,
                "by": self.plan.plan_id,
                "at": to_iso(self.kb.clock()),
            },
        )
        return self._end(seq, "done", op, doc_ids=[doc_id], prev=prev, reason=op.category)


def _rels(root: Path, paths: list[Path]) -> list[str]:
    return [p.relative_to(root).as_posix() for p in paths]


def _change(line: dict[str, Any]) -> dict[str, Any]:
    doc_ids = line.get("doc_ids") or []
    return {
        "seq": line["seq"],
        "op": line["op"],
        "outcome": line["step"],
        "doc_id": doc_ids[0] if len(doc_ids) == 1 else None,
        "from": line.get("from"),
        "to": line.get("to"),
        "reason": line.get("reason", ""),
        **({"detail": line["detail"]} if line.get("detail") else {}),
    }
