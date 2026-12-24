"""Undo an applied plan from its journal, newest operation first.

Undo moves files back (never over a file that is there now: a taken name gets a suffix), puts
trashed files back from ``.tct/bin/<plan_id>/``, restores markers and placements, and sets aside
what the plan created (folders it made, files it wrote) into a new trash batch of reason ``undo``:
nothing is deleted. Records are re-homed by the same lineage operations as apply, so ``locations``
and ``last_change`` grow: history is never rewritten.
"""

from __future__ import annotations

import hashlib
import os
from typing import Any

from telcontar.core.clock import to_iso
from telcontar.core.documents import DocumentRepository
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.plans import fsops
from telcontar.core.plans.apply import Journal, Tree, content_id_of, rel_path
from telcontar.core.plans.model import Plan, PlanState, PlanStore
from telcontar.core.repository import bin as trash
from telcontar.core.repository.base import KnowledgeBase
from telcontar.core.safety.collisions import free_path, is_taken

UNDOABLE = frozenset({PlanState.applied, PlanState.partially_applied})


def undo_plan(kb: KnowledgeBase, plan_id: str, actor: str) -> dict[str, Any]:
    store = PlanStore(kb.layout)
    plan = store.get(plan_id)
    if plan.state not in UNDOABLE:
        raise TctError(
            ErrorCode.invalid_argument,
            f"plan {plan.plan_id} is {plan.state}: only an applied plan can be undone",
            "",
            {"plan_id": plan.plan_id, "state": plan.state.value},
        )
    journal = Journal(kb.layout, plan.plan_id, kb.clock)
    undo = _Undo(kb, plan, journal, DocumentRepository(kb.records, clock=kb.clock))
    try:
        counts = undo.run()
    finally:
        journal.close()
    kb.records.sync()
    kb.state.catch_up()
    plan.state = PlanState.undone
    plan.updated_at = to_iso(kb.clock())
    store.save(plan)
    kb.history.append(
        "plan.undone",
        actor=actor,
        summary=f"plan {plan.plan_id} undone: {counts['reverted']} reverted, "
        f"{counts['kept']} left as they are",
        data={"plan_id": plan.plan_id, "counts": counts, "undo_batch": undo.batch_id},
    )
    return {"plan_id": plan.plan_id, "state": plan.state.value, "counts": counts}


class _Undo:
    def __init__(self, kb: KnowledgeBase, plan: Plan, journal: Journal, docs: Any) -> None:
        self.kb, self.plan, self.journal = kb, plan, journal
        self.root = kb.root
        self.scan = kb.new_id()  # the lineage id of this undo
        self.tree = Tree(docs)
        self.docs = docs
        self.batch_id = kb.new_id()
        self.batch = kb.layout.bin / self.batch_id
        self.set_aside_entries: list[dict[str, Any]] = []

    def run(self) -> dict[str, int]:
        latest = self.journal.latest()
        todo = [line for _, line in sorted(latest.items(), reverse=True) if line["step"] == "done"]
        reverted = kept = 0
        for line in todo:
            ok = self._revert(line)
            self.journal.append(
                seq=line["seq"], step="reverted" if ok else "revert_skipped", op=line["op"]
            )
            reverted += ok
            kept += not ok
        if self.set_aside_entries:
            trash.write_manifest(
                self.batch,
                reason="undo",
                at=to_iso(self.kb.clock()),
                entries=self.set_aside_entries,
                plan_id=self.plan.plan_id,
            )
        return {"reverted": reverted, "kept": kept}

    # -- one step ---------------------------------------------------------------------------

    def _revert(self, line: dict[str, Any]) -> bool:
        op = line["op"]
        if op in ("move", "rename", "archive"):
            ok = self._move_back(line)
        elif op == "trash":
            ok = self._restore(line)
        elif op == "quarantine":
            for doc_id in line["doc_ids"]:
                self.docs.set_marker(doc_id, "quarantined", bool(line.get("prev")))
            ok = True
        elif op == "set_category":
            doc_id = line["doc_ids"][0]
            prev = line.get("prev")
            if prev is None:
                self.kb.records.tombstone("placement", doc_id)
            else:
                self.kb.records.upsert("placement", doc_id, prev)
            ok = True
        else:  # mkdir, write_file: set aside what the plan created
            ok = self._set_aside(line.get("to"), is_file=op == "write_file")
        if ok:
            for rel in reversed(line.get("created_dirs") or []):
                self._set_aside_dir(rel)
        return ok

    def _move_back(self, line: dict[str, Any]) -> bool:
        src, dst = line["from"], line["to"]
        here, there = rel_path(self.root, dst), rel_path(self.root, src)
        if not os.path.lexists(here):
            return False
        target = free_path(there, is_dir=here.is_dir()) if is_taken(there) else there
        fsops.make_dirs(target.parent, self.root)
        fsops.move_no_clobber(here, target)
        back = target.relative_to(self.root).as_posix()
        self.tree.moved(
            [d for d in line.get("doc_ids") or [] if d in self.tree.path_of], dst, back, self.scan
        )
        return True

    def _restore(self, line: dict[str, Any]) -> bool:
        src, stored = line["from"], line["to"]
        there = rel_path(self.root, stored)
        if not os.path.lexists(there):
            return False
        want = rel_path(self.root, src)
        target = free_path(want, is_dir=there.is_dir()) if is_taken(want) else want
        fsops.make_dirs(target.parent, self.root)
        fsops.move_no_clobber(there, target)
        back = target.relative_to(self.root).as_posix()
        for doc_id in line.get("doc_ids") or []:
            old = line["doc_paths"][doc_id] if "doc_paths" in line else None
            path = back if old is None else back + old[len(src) :]
            self.tree.restored(doc_id, path, self.scan)
        return True

    def _set_aside(self, rel: str | None, *, is_file: bool) -> bool:
        if rel is None:
            return False
        here = rel_path(self.root, rel)
        if not os.path.lexists(here):
            return False
        if is_file and not self._unchanged_since_write(here, rel):
            return False
        stored = free_path(self.batch / rel)
        fsops.make_dirs(stored.parent, self.kb.layout.tct)
        fsops.move_no_clobber(here, stored)
        self.set_aside_entries.append(
            {
                "original": rel,
                "stored": stored.relative_to(self.batch).as_posix(),
                "content_id": None,
                "why": "undo",
                "doc_id": None,
            }
        )
        return True

    def _unchanged_since_write(self, here: Any, rel: str) -> bool:
        """A file the plan wrote is set aside only if nobody edited it since."""
        for op in self.plan.ops:
            if op.op == "write_file" and op.path.replace("\\", "/") == rel:
                return bool(content_id_of(here) == _content_id_of_text(op.content))
        return True

    def _set_aside_dir(self, rel: str) -> None:
        here = rel_path(self.root, rel)
        if here.is_dir() and not any(here.iterdir()):  # only an empty folder the plan made
            self._set_aside(rel, is_file=False)


def _content_id_of_text(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()
