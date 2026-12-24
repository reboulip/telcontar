"""What happened to every file and every tracked document since the last scan (pure, no I/O).

``classify`` takes the documents the records know (``Tracked``) and the files the walk found
(``Observed``, each with its content id) and returns one ``Change`` per document or file. The
scanner stores the non-trivial changes, then writes them to the records.

Order (first match wins; a claimed file or document takes no further part):

1. A live document and a file at the same path (exact string, never case-folded): ``unchanged``
   if the content id is the same, ``modified`` if not.
2. A *missing* document whose own path holds an unclaimed file: ``present`` (same content, the
   document is back) or ``modified`` (other content: the old file was replaced). This runs before
   the content match so that a file at its own old path is never read as a move to itself.
3. Content moves. Per content id, the unclaimed files are paired with the unclaimed documents of
   that content (live ones whose path vanished, and missing ones): ``moved``. Three passes, each
   in sorted order: same file name, then same parent folder, then any (lexical). Names are
   compared with ``collision_key`` (NFC and casefold), so a case-only rename is a move.
4. A file still unclaimed: ``new``.
5. A live document still unclaimed: ``missing`` (sticky: a document that is already missing gets no
   new change).

Documents under an ignored path get no change. Documents at a *protected* path (a folder the walk
could not read, a nested base, a link, a file that could not be hashed) never become missing and
never pair: not seeing them proves nothing.

Known limits, on purpose (ADR-31): swapping two names gives ``modified`` twice, not two moves; an
old document whose path now holds another file reads as ``modified``, not as a new file; all empty
files share one content id and so are duplicates of each other.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Literal

from telcontar.core.safety.collisions import collision_key

Op = Literal["unchanged", "modified", "present", "moved", "new", "missing"]
OPS: tuple[Op, ...] = ("unchanged", "modified", "present", "moved", "new", "missing")


@dataclass(frozen=True)
class Tracked:
    """A document as the records hold it."""

    doc_id: str
    path: str
    content_id: str
    missing: bool = False
    ignored: bool = False


@dataclass(frozen=True)
class Observed:
    """A file the walk found, with the content id of its bytes."""

    rel: str
    content_id: str
    size: int = 0


@dataclass(frozen=True)
class Change:
    """What to do with one document or file. ``doc_id`` is ``None`` for ``new`` until the
    scanner allocates one. ``path`` is where the file is now (for ``missing``: the last path)."""

    op: Op
    path: str
    doc_id: str | None = None
    content_id: str | None = None
    size: int | None = None
    from_path: str | None = None


def _never(path: str) -> bool:
    return False


def _parent(path: str) -> str:
    return path.rpartition("/")[0]


def _name(path: str) -> str:
    return path.rpartition("/")[2]


def _name_key(path: str) -> str:
    return collision_key(_name(path))


def _parent_key(path: str) -> str:
    return collision_key(_parent(path))


def _by_path(docs: Iterable[Tracked]) -> list[Tracked]:
    return sorted(docs, key=lambda doc: (doc.path, doc.doc_id))


def classify(
    tracked: Iterable[Tracked],
    observed: Iterable[Observed],
    protected: Callable[[str], bool] = _never,
) -> list[Change]:
    """The change of every document and file, sorted by ``(path, op, doc_id)``.

    ``protected(path)`` says that a document at ``path`` must not be judged (see the module
    docstring). ``unchanged`` entries are included: the scanner drops them.
    """
    files = {item.rel: item for item in observed}
    docs = _by_path(doc for doc in tracked if not doc.ignored)
    claimed_files: set[str] = set()
    claimed_docs: set[str] = set()
    changes: list[Change] = []

    live_at: dict[str, list[Tracked]] = defaultdict(list)
    missing_at: dict[str, list[Tracked]] = defaultdict(list)
    for doc in docs:
        (missing_at if doc.missing else live_at)[doc.path].append(doc)

    # 1. A live document at the path of a file.
    for path, group in live_at.items():
        item = files.get(path)
        if item is None:
            continue
        doc = group[0]
        op: Op = "unchanged" if doc.content_id == item.content_id else "modified"
        changes.append(Change(op, path, doc.doc_id, item.content_id, item.size))
        claimed_files.add(path)
        claimed_docs.add(doc.doc_id)

    # 2. A missing document whose own path holds a file nobody claimed.
    for path, group in missing_at.items():
        item = files.get(path)
        if item is None or path in claimed_files:
            continue
        doc = group[-1]  # the latest document that lived there
        op = "present" if doc.content_id == item.content_id else "modified"
        changes.append(Change(op, path, doc.doc_id, item.content_id, item.size))
        claimed_files.add(path)
        claimed_docs.add(doc.doc_id)

    # 3. Content moves: unclaimed files against unclaimed documents of the same content.
    loose_files: dict[str, list[Observed]] = defaultdict(list)
    for path in sorted(files):
        if path not in claimed_files:
            loose_files[files[path].content_id].append(files[path])
    loose_docs: dict[str, list[Tracked]] = defaultdict(list)
    for doc in docs:
        if doc.doc_id not in claimed_docs and not protected(doc.path):
            loose_docs[doc.content_id].append(doc)
    for content_id in sorted(loose_files):
        candidates = loose_docs.get(content_id)
        if not candidates:
            continue
        for item, doc in _pair(loose_files[content_id], candidates):
            changes.append(Change("moved", item.rel, doc.doc_id, content_id, item.size, doc.path))
            claimed_files.add(item.rel)
            claimed_docs.add(doc.doc_id)

    # 4. Files nobody owns are new.
    for path in sorted(files):
        if path not in claimed_files:
            item = files[path]
            changes.append(Change("new", path, None, item.content_id, item.size))

    # 5. Live documents nobody found are missing. A missing one stays as it is.
    for doc in docs:
        if doc.missing or doc.doc_id in claimed_docs or protected(doc.path):
            continue
        changes.append(Change("missing", doc.path, doc.doc_id, doc.content_id))

    return sorted(changes, key=lambda change: (change.path, change.op, change.doc_id or ""))


def _pair(files: list[Observed], docs: list[Tracked]) -> list[tuple[Observed, Tracked]]:
    """Pair files with documents of one content: same name, then same parent, then lexical."""
    pairs: list[tuple[Observed, Tracked]] = []
    rest_files, rest_docs = list(files), list(docs)
    for key in (_name_key, _parent_key):
        buckets: dict[str, list[Tracked]] = defaultdict(list)
        for doc in rest_docs:
            buckets[key(doc.path)].append(doc)
        unpaired: list[Observed] = []
        for item in rest_files:
            bucket = buckets.get(key(item.rel))
            if bucket:
                pairs.append((item, bucket.pop(0)))
            else:
                unpaired.append(item)
        rest_files = unpaired
        rest_docs = _by_path(doc for bucket in buckets.values() for doc in bucket)
    pairs.extend(zip(rest_files, rest_docs, strict=False))
    return pairs
