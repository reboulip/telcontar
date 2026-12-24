"""Preview a plan: simulate it against the base, change nothing, and say what would happen.

The simulation walks the operations in order over the documents of the projection and the real
folders. A ``path`` in operation N names the tree after operations 0..N-1; a ``doc`` follows the
document. It answers with the ``changes`` (what each operation would do, with the real
destination name after a collision) and the ``checks`` (what a person must look at):

- ``name_collision`` (warning when the name is made unique or the file skipped, error when the
  operation asked to ``fail``, and always an error for ``write_file``);
- ``path_too_long`` (over 260 characters on disk) and ``path_too_long_sharepoint`` (over 400
  characters inside the base): warnings;
- ``forbidden_character``, ``reserved_name``, ``trailing_dot_or_space``: errors, on every OS,
  for each name the plan creates (a base syncs to Windows and SharePoint);
- ``emptied_folder`` and ``marked_document`` (quarantined or excluded): warnings;
- ``source_missing`` and ``invalid_target``: errors.
"""

from __future__ import annotations

import os
from collections import Counter
from functools import cached_property
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any, Literal

from pathvalidate import ValidationError, validate_filename
from pathvalidate.error import ErrorReason
from pydantic import BaseModel, ConfigDict, Field

from telcontar.core import taxonomy
from telcontar.core.errors import TctError
from telcontar.core.plans.model import NOTES_PREFIX, Plan
from telcontar.core.repository.base import KnowledgeBase
from telcontar.core.safety.collisions import collision_key, is_taken, numbered
from telcontar.core.safety.confinement import confine

MAX_ABSOLUTE = 260
MAX_SHAREPOINT = 400
Level = Literal["error", "warning"]
Outcome = Literal["ok", "suffixed", "skipped", "failed"]


class Change(BaseModel):
    """What one operation would do. ``docs`` counts the documents under a folder."""

    model_config = ConfigDict(populate_by_name=True, serialize_by_alias=True)

    seq: int
    op: str
    doc_id: str | None = None
    from_: str | None = Field(default=None, alias="from")
    to: str | None = None
    outcome: Outcome
    reason: str = ""
    docs: int | None = None
    bytes: int | None = None
    conformance: str | None = None
    """Against the approved policy: ``conforms``, ``below_threshold`` or ``deviation:<why>``."""


class Check(BaseModel):
    code: str
    level: Level
    seq: int | None = None
    path: str = ""
    detail: str = ""


class Counts(BaseModel):
    ops: dict[str, int]
    suffixed: int
    skipped: int
    errors: int
    warnings: int
    by_code: dict[str, int] = Field(default_factory=dict)
    """Number of checks per code (``name_too_long``, ...), errors and warnings together."""


@dataclass
class Simulation:
    changes: list[Change] = field(default_factory=list)
    checks: list[Check] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not any(check.level == "error" for check in self.checks)

    def counts(self, plan: Plan) -> Counts:
        return Counts(
            ops=dict(Counter(op.op for op in plan.ops)),
            suffixed=sum(change.outcome == "suffixed" for change in self.changes),
            skipped=sum(change.outcome == "skipped" for change in self.changes),
            errors=sum(check.level == "error" for check in self.checks),
            warnings=sum(check.level == "warning" for check in self.checks),
            by_code=dict(Counter(check.code for check in self.checks)),
        )


@dataclass
class _Target:
    rel: str
    kind: Literal["doc", "dir", "file"]
    doc_ids: list[str]


def simulate(kb: KnowledgeBase, plan: Plan) -> Simulation:
    return _Run(kb, plan).run()


class _Run:
    def __init__(self, kb: KnowledgeBase, plan: Plan) -> None:
        self.kb, self.plan, self.root = kb, plan, kb.root
        last = kb.history.last("scan")
        latest = last.data.get("scan_id") if last is not None else None
        rows = kb.state.documents_with_state(latest if isinstance(latest, str) else None)
        self.rows = {row["doc_id"]: row for row in rows}
        self.path_of = {
            row["doc_id"]: row["path"]
            for row in rows
            if row["missing_since"] is None and not row["ignored"]
        }
        self.by_path = {path: doc_id for doc_id, path in self.path_of.items()}
        self.claimed: set[str] = set()  # collision keys the plan fills
        self.vacated: set[str] = set()  # collision keys the plan empties
        self.made: set[str] = set()  # folders the plan creates
        self.sim = Simulation()
        self.seq = 0
        self.parents: set[str] = set()
        self.before = _dir_counts(self.path_of.values())

    # -- the walk ---------------------------------------------------------------------------

    def run(self) -> Simulation:
        for self.seq, op in enumerate(self.plan.ops):
            handler = getattr(self, f"_{op.op}")
            try:
                handler(op)
            except TctError as exc:
                self._check("invalid_target", "error", getattr(op, "path", "") or "", exc.message)
                self._change(op.op, "failed", reason="invalid_target")
        after = _dir_counts(self.path_of.values())
        for folder in sorted(self.parents):
            if self.before[folder] and not after[folder]:
                self.sim.checks.append(
                    Check(
                        code="emptied_folder",
                        level="warning",
                        path=folder,
                        detail="no document stays in it",
                    )
                )
        return self.sim

    def _check(self, code: str, level: Level, path: str, detail: str) -> None:
        self.sim.checks.append(
            Check(code=code, level=level, seq=self.seq, path=path, detail=detail)
        )

    def _change(self, op: str, outcome: Outcome, **values: Any) -> None:
        self.sim.changes.append(Change(seq=self.seq, op=op, outcome=outcome, **values))

    # -- references -------------------------------------------------------------------------

    def _resolve(self, op: Any) -> _Target | None:
        """The document, folder or file an operation names; ``None`` after reporting why not."""
        if getattr(op, "doc", None) is not None:
            doc_id = op.doc.upper()
            if doc_id not in self.path_of:
                self._check("source_missing", "error", op.doc, "no live document has this id")
                self._change(op.op, "failed", doc_id=op.doc, reason="source_missing")
                return None
            return _Target(self.path_of[doc_id], "doc", [doc_id])
        rel = confine(self.root, op.path).rel
        key = collision_key(rel)
        if rel in self.by_path:
            return _Target(rel, "doc", [self.by_path[rel]])
        prefix = rel + "/"
        under = [d for d, p in self.path_of.items() if p.startswith(prefix)]
        gone = key in self.vacated
        if not gone and (under or key in self.made or (self.root / rel).is_dir()):
            return _Target(rel, "dir", under)
        if not gone and os.path.lexists(self.root / rel):
            return _Target(rel, "file", [])
        self._check("source_missing", "error", rel, "nothing is at this path")
        self._change(op.op, "failed", from_=rel, reason="source_missing")
        return None

    def _marked(self, target: _Target) -> None:
        marked = [
            d for d in target.doc_ids if self.rows[d]["quarantined"] or self.rows[d]["excluded"]
        ]
        if marked:
            self._check(
                "marked_document", "warning", target.rel, f"{len(marked)} quarantined or excluded"
            )

    # -- names and collisions ---------------------------------------------------------------

    def _taken(self, rel: str) -> bool:
        key = collision_key(rel)
        if key in self.claimed:
            return True
        return False if key in self.vacated else is_taken(self.root / rel)

    def _folder_exists(self, rel: str) -> bool:
        return collision_key(rel) in self.made or (self.root / rel).is_dir()

    def _new_folders(self, folder: str) -> None:
        """Check every folder name of ``folder`` that does not exist yet, and remember it."""
        built = ""
        for part in PurePosixPath(folder).parts:
            built = f"{built}/{part}" if built else part
            if self._folder_exists(built):
                continue
            if self._taken(built):
                raise TctError("invalid_target", f"{built!r} is a file, not a folder")
            self._names(part, built)
            self.made.add(collision_key(built))

    def _names(self, name: str, shown: str) -> None:
        if name.endswith((".", " ")) and name not in (".", ".."):
            self._check("trailing_dot_or_space", "error", shown, "Windows drops it")
            return
        try:
            validate_filename(name, platform="universal")
        except ValidationError as exc:
            code = {
                ErrorReason.RESERVED_NAME: "reserved_name",
                ErrorReason.INVALID_LENGTH: "path_too_long",
            }.get(exc.reason, "forbidden_character")
            self._check(code, "error", shown, f"{name!r} is not a valid name everywhere")

    def _lengths(self, rel: str, *, absolute: Path | None = None) -> None:
        if len(os.fspath(absolute or self.root / rel)) > MAX_ABSOLUTE:
            self._check("path_too_long", "warning", rel, f"over {MAX_ABSOLUTE} characters on disk")
        if len(rel) > MAX_SHAREPOINT:
            self._check(
                "path_too_long_sharepoint", "warning", rel, f"over {MAX_SHAREPOINT} characters"
            )

    def _place(self, op: Any, source: str, dest: str) -> tuple[str, Outcome, str]:
        """The final destination under the collision policy: ``(rel, outcome, reason)``."""
        if not self._taken(dest):
            return dest, "ok", ""
        policy = getattr(op, "on_collision", "fail")
        if policy == "skip":
            self._check("name_collision", "warning", dest, "the name is taken: skipped")
            return dest, "skipped", "name_collision"
        if policy == "fail":
            self._check("name_collision", "error", dest, "the name is taken")
            return dest, "failed", "name_collision"
        is_dir = (self.root / source).is_dir() or collision_key(source) in self.made
        number = 2
        while True:
            candidate = numbered(Path(dest), number, is_dir=is_dir).as_posix()
            if not self._taken(candidate):
                self._check(
                    "name_collision", "warning", dest, f"the name is taken: now {candidate}"
                )
                return candidate, "suffixed", "name_collision"
            number += 1

    # -- moving things in the overlay -------------------------------------------------------

    def _relocate(self, target: _Target, dest: str) -> None:
        old = target.rel
        for doc_id in target.doc_ids:
            current = self.path_of[doc_id]
            moved = dest + current[len(old) :]
            del self.by_path[current]
            self.path_of[doc_id] = moved
            self.by_path[moved] = doc_id
        self.parents.add(_parent(old))
        self.parents.discard("")
        old_key = collision_key(old)
        self.vacated.add(old_key)
        self.claimed.discard(old_key)
        self.claimed.add(collision_key(dest))
        self.vacated.discard(collision_key(dest))

    def _into(self, op: Any, target: _Target, folder: str) -> None:
        """Move ``target`` into ``folder`` (the shared part of ``move`` and ``archive``)."""
        dest_dir = confine(self.root, folder).rel
        name = PurePosixPath(target.rel).name
        if dest_dir == target.rel or dest_dir.startswith(target.rel + "/"):
            raise TctError("invalid_target", "a folder cannot go into itself")
        self._marked(target)
        if _parent(target.rel) == dest_dir:
            self._change(
                op.op, "skipped", doc_id=_one(target), from_=target.rel, reason="unchanged"
            )
            return
        self._new_folders(dest_dir)
        rel, outcome, reason = self._place(op, target.rel, f"{dest_dir}/{name}")
        if outcome in ("ok", "suffixed"):
            self._lengths(rel)
            self._relocate(target, rel)
        self._change(
            op.op, outcome, doc_id=_one(target), from_=target.rel, to=rel, reason=reason,
            docs=len(target.doc_ids) if target.kind == "dir" else None,
        )  # fmt: skip

    # -- the operations ---------------------------------------------------------------------

    def _move(self, op: Any) -> None:
        if target := self._resolve(op):
            self._into(op, target, op.dest_dir)

    def _archive(self, op: Any) -> None:
        if target := self._resolve(op):
            self._into(op, target, op.dest)

    def _rename(self, op: Any) -> None:
        if not (target := self._resolve(op)):
            return
        if op.new_name in ("", ".", "..") or "/" in op.new_name or "\\" in op.new_name:
            raise TctError("invalid_target", f"{op.new_name!r} is not a bare name")
        parent = _parent(target.rel)
        dest = f"{parent}/{op.new_name}" if parent else op.new_name
        self._marked(target)
        if dest == target.rel:
            self._change(
                "rename", "skipped", doc_id=_one(target), from_=target.rel, reason="unchanged"
            )
            return
        self._names(op.new_name, dest)
        if collision_key(dest) == collision_key(target.rel):
            self.vacated.add(collision_key(target.rel))  # a case-only rename does not meet itself
        rel, outcome, reason = self._place(op, target.rel, dest)
        if outcome in ("ok", "suffixed"):
            self._lengths(rel)
            self._relocate(target, rel)
        self._change(
            "rename", outcome, doc_id=_one(target), from_=target.rel, to=rel, reason=reason,
            docs=len(target.doc_ids) if target.kind == "dir" else None,
        )  # fmt: skip

    def _mkdir(self, op: Any) -> None:
        rel = confine(self.root, op.path).rel
        if self._folder_exists(rel):
            self._change("mkdir", "skipped", to=rel, reason="exists")
            return
        self._new_folders(rel)
        self._lengths(rel)
        self._change("mkdir", "ok", to=rel)

    def _trash(self, op: Any) -> None:
        if not (target := self._resolve(op)):
            return
        self._marked(target)
        bin_rel = f".tct/bin/{self.plan.batch_name}/{target.rel}"
        self._lengths(bin_rel, absolute=self.root / bin_rel)
        for doc_id in target.doc_ids:
            self.by_path.pop(self.path_of.pop(doc_id), None)
        self.parents.add(_parent(target.rel))
        self.parents.discard("")
        self.vacated.add(collision_key(target.rel))
        self._change(
            "trash", "ok", doc_id=_one(target), from_=target.rel, to=bin_rel, reason=op.reason,
            docs=len(target.doc_ids) if target.kind == "dir" else None,
        )  # fmt: skip

    def _quarantine(self, op: Any) -> None:
        if not (target := self._resolve(op)):
            return
        if self.rows[target.doc_ids[0]]["quarantined"]:
            self._change(
                "quarantine",
                "skipped",
                doc_id=op.doc,
                from_=target.rel,
                reason="already_quarantined",
            )
            return
        self._change("quarantine", "ok", doc_id=op.doc, from_=target.rel, reason=op.reason)

    def _write_file(self, op: Any) -> None:
        reserved = op.path.replace("\\", "/").startswith(NOTES_PREFIX)
        rel = confine(self.root, op.path, allow_reserved=reserved).rel
        parent = _parent(rel)
        if parent and not reserved:
            self._new_folders(parent)
        if self._taken(rel):
            self._check("name_collision", "error", rel, "a file or folder is already there")
            self._change("write_file", "failed", to=rel, reason="name_collision")
            return
        if not reserved:
            self._names(PurePosixPath(rel).name, rel)
        self._lengths(rel)
        self.claimed.add(collision_key(rel))
        self._change("write_file", "ok", to=rel, bytes=len(op.content.encode("utf-8")))

    @cached_property
    def _taxonomy(self) -> taxonomy.Taxonomy | None:
        """Read once for the whole plan: a plan can file hundreds of documents."""
        version = self.plan.taxonomy_version
        layout = self.kb.layout
        return taxonomy.get(layout, version) if version else taxonomy.target(layout)

    def _set_category(self, op: Any) -> None:
        if target := self._resolve(op):
            known = self._taxonomy
            if known and op.category not in {c.id for c in known.categories}:
                self._check(
                    "unknown_category",
                    "error",
                    target.rel,
                    f"{op.category!r} is not a category of taxonomy v{known.version}",
                )
                self._change(
                    "set_category", "failed", doc_id=op.doc, from_=target.rel, reason=op.category
                )
                return
            self._change("set_category", "ok", doc_id=op.doc, from_=target.rel, reason=op.category)


def _parent(rel: str) -> str:
    parent = PurePosixPath(rel).parent.as_posix()
    return "" if parent == "." else parent


def _one(target: _Target) -> str | None:
    return target.doc_ids[0] if target.kind == "doc" else None


def _dir_counts(paths: Any) -> Counter[str]:
    """How many documents sit below each folder (any depth)."""
    counts: Counter[str] = Counter()
    for path in paths:
        parts = PurePosixPath(path).parts[:-1]
        for end in range(1, len(parts) + 1):
            counts["/".join(parts[:end])] += 1
    return counts
