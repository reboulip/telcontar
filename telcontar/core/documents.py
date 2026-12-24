"""Document and content records, and the repositories that write them.

Two records describe a file (ADR-24):

* A **document** (``doc`` kind, keyed by ``doc_id``, a ULID) is one file's lineage. It follows the
  file across moves and modifications: a move keeps the content and changes the path, a
  modification keeps the lineage and changes the content id, and the old content id goes to
  ``versions``. Duplicates are several documents that share one ``content_id``.
* A **content** record (``content`` kind, keyed by ``content_id``, ``sha256:<hex>``) is what is
  known about a file's bytes: its size, its embedded metadata and the fields deduced from the
  content. Analysis is shared by every document with the same content.

Fields deduced from the file's *location* (sources ``filename`` and ``path``) live on the document
record, since two copies of one file have different names. Every other source writes to the content
record. Each field value carries its provenance (``provenance.py``); ``merged_fields`` combines the
two records into the value a reader should see.

The invariant ``path == the location whose until is null`` holds after every operation. ``until``
and ``scan`` of a version or location say when and by which scan the entry was closed; both stay
null while the entry is current.

Repositories are thin: they read a record, change a copy, and write it with one ``upsert``, so an
operation that changes nothing writes no line (a rescan of an unchanged tree writes nothing).
``at`` values come from the injected ``clock``, ids from the injected ``new_id``. Batching is the
caller's job (``RecordStore.batch()``). A stored record that no longer fits its schema raises
``kb_invalid`` when read.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterator, Sequence
from typing import Any, Generic, Literal, TypeVar

from pydantic import AliasChoices, BaseModel, Field, ValidationError

from telcontar.core.clock import Clock, now_iso, parse_iso
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.ids import ContentId, is_content_id, new_ulid
from telcontar.core.provenance import (
    LOCATION_SOURCES,
    FieldValue,
    StoredModel,
    place_field,
    strength,
)
from telcontar.core.repository.store import RecordKind, RecordStore

M = TypeVar("M", bound=BaseModel)

DOC_MARKERS = ("excluded", "quarantined", "trashed")


# -- models --------------------------------------------------------------------------------------


class Stamp(StoredModel):
    """A moment and the scan that observed it."""

    at: str
    scan: str


class Change(StoredModel):
    """The last change of a document: ``from`` is the old path of a move, else null."""

    kind: Literal["new", "modified", "moved"]
    at: str
    scan: str
    from_: str | None = Field(
        default=None, validation_alias=AliasChoices("from", "from_"), serialization_alias="from"
    )


class Version(StoredModel):
    """A previous content of a document, closed by the modification at ``until``."""

    content_id: ContentId
    until: str | None = None
    scan: str | None = None


class Location(StoredModel):
    """A path a document had. ``until`` and ``scan`` are null for the current one."""

    path: str
    until: str | None = None
    scan: str | None = None


class Prequal(StoredModel):
    """The stamp of the L1 pre-qualification that last ran on a record."""

    producer: str
    at: str


class Failure(StoredModel):
    """Why extraction or analysis is impossible for a content (``failed`` marker)."""

    reason: str
    at: str


class DocMarkers(StoredModel):
    excluded: bool = False
    quarantined: bool = False
    trashed: bool = False  # a plan moved the file to the trash (``plan.undo`` clears it)


class ContentMarkers(StoredModel):
    failed: Failure | None = None


class DocumentRecord(StoredModel):
    """The ``data`` of a ``doc`` record. No level and no ``stale`` flag are stored: they are
    computed."""

    path: str
    content_id: ContentId
    first_seen: Stamp
    last_change: Change
    missing: Stamp | None = None
    versions: list[Version] = Field(default_factory=list)
    locations: list[Location] = Field(default_factory=list)
    fields: dict[str, FieldValue] = Field(default_factory=dict)
    proposals: dict[str, list[FieldValue]] = Field(default_factory=dict)
    markers: DocMarkers = Field(default_factory=DocMarkers)
    prequal: Prequal | None = None


class ContentRecord(StoredModel):
    """The ``data`` of a ``content`` record. ``embedded`` holds the raw metadata read from the
    file itself (``title``, ``author``, ``created``, ``modified``, ``last_modified_by``)."""

    size: int = Field(ge=0)
    fields: dict[str, FieldValue] = Field(default_factory=dict)
    proposals: dict[str, list[FieldValue]] = Field(default_factory=dict)
    markers: ContentMarkers = Field(default_factory=ContentMarkers)
    embedded: dict[str, Any] | None = None
    prequal: Prequal | None = None


def dump_record(model: BaseModel) -> dict[str, Any]:
    """The stored form of a model: JSON values, aliases applied (``from``, not ``from_``)."""
    return model.model_dump(mode="json", by_alias=True)


def _parse(model: type[M], kind: str, record_id: str, data: dict[str, Any]) -> M:
    """A stored record as a model. A record that does not fit raises ``kb_invalid``."""
    try:
        return model.model_validate(data)
    except ValidationError as exc:
        problems = [
            {"where": ".".join(str(part) for part in err["loc"]), "problem": err["msg"]}
            for err in exc.errors(include_url=False, include_context=False, include_input=False)
        ]
        raise TctError(
            ErrorCode.kb_invalid,
            f"the {kind} record {record_id} does not fit its schema",
            "The base may come from a newer version, or the file was edited by hand.",
            {"kind": kind, "id": record_id, "errors": problems[:5]},
        ) from exc


# -- argument checks -----------------------------------------------------------------------------


def _bad(message: str, hint: str = "") -> TctError:
    return TctError(ErrorCode.invalid_argument, message, hint)


def _check_content_id(content_id: str) -> str:
    if not is_content_id(content_id):
        raise _bad("not a content id", "A content id is sha256: and 64 lower-case hex digits.")
    return content_id


def _check_path(path: str) -> str:
    if not path or path.startswith("/") or ".." in path.split("/"):
        raise _bad("not a base-relative path", "Record paths are relative and use '/'.")
    return path


def _check_scan(scan: str) -> str:
    if not scan:
        raise _bad("a scan id is needed")
    return scan


def _check_name(name: str) -> str:
    if not name:
        raise _bad("a field name is needed")
    return name


def _check_location_field(name: str, value: FieldValue) -> None:
    _check_name(name)
    if value.source not in LOCATION_SOURCES:
        raise _bad(
            f"a document record holds only filename and path fields, not {value.source}",
            "Fields from other sources belong to the content record.",
        )


def _check_content_field(name: str, value: FieldValue) -> None:
    _check_name(name)
    if value.source in LOCATION_SOURCES:
        raise _bad(
            f"a content record cannot hold a {value.source} field",
            "Fields deduced from the name or the path belong to the document record.",
        )


# -- repositories --------------------------------------------------------------------------------


class _Repository(Generic[M]):
    """Read a record as a model; change a copy and write it back only if it differs."""

    def __init__(
        self,
        store: RecordStore,
        kind: RecordKind,
        model: type[M],
        *,
        clock: Clock,
    ) -> None:
        self._store = store
        self._kind = kind
        self._model = model
        self._clock = clock
        self._lock = threading.RLock()

    def get(self, record_id: str) -> M | None:
        data = self._store.get(self._kind, record_id)
        return None if data is None else _parse(self._model, self._kind, record_id, data)

    def all(self) -> Iterator[tuple[str, M]]:
        """Every live record as ``(id, model)``, sorted by id."""
        for record_id, data in self._store.live(self._kind):
            yield record_id, _parse(self._model, self._kind, record_id, data)

    def _update(self, record_id: str, apply: Callable[[M, str], object], *, what: str) -> bool:
        """Run ``apply(copy, at)`` on a copy of the record and write it if it changed. Return
        whether a line was written."""
        with self._lock:
            old = self.get(record_id)
            if old is None:
                raise _bad(f"unknown {what}: {record_id}")
            new = old.model_copy(deep=True)
            apply(new, now_iso(self._clock))
            if dump_record(old) == dump_record(new):
                return False
            return self._store.upsert(self._kind, record_id, dump_record(new))


class DocumentRepository(_Repository[DocumentRecord]):
    """The documents of a base: lineage operations and lookups. Scan ids are ULID strings."""

    def __init__(
        self,
        store: RecordStore,
        *,
        clock: Clock,
        new_id: Callable[[], str] = new_ulid,
    ) -> None:
        super().__init__(store, RecordKind.doc, DocumentRecord, clock=clock)
        self._new_id = new_id

    # -- lookups ------------------------------------------------------------------------------

    def index_by_path(self) -> dict[str, str]:
        """``{path: doc_id}`` for every document, **missing ones included** (the scanner needs
        the old path of a missing document). The path is the one stored: compare with
        ``collision_key``. If two documents share a path, a present one wins over a missing one,
        then the later id."""
        index: dict[str, str] = {}
        present_paths: set[str] = set()
        for doc_id, doc in self.all():
            is_present = doc.missing is None
            if is_present or doc.path not in present_paths:
                index[doc.path] = doc_id
            if is_present:
                present_paths.add(doc.path)
        return index

    def index_by_content(self) -> dict[str, list[str]]:
        """``{content_id: [doc_id, ...]}`` for the documents that are not missing, ids sorted."""
        index: dict[str, list[str]] = {}
        for doc_id, doc in self.all():
            if doc.missing is None:
                index.setdefault(doc.content_id, []).append(doc_id)
        return index

    # -- lineage ------------------------------------------------------------------------------

    def create(self, path: str, content_id: str, *, scan: str, doc_id: str | None = None) -> str:
        """Start the lineage of a file seen for the first time. Return the new ``doc_id``.

        ``doc_id`` lets a caller choose the id in advance (the scanner stores the ids of the
        documents it is about to create, so a replay after a crash finds them again). It must be
        a non-empty string that no live document uses.
        """
        _check_path(path)
        _check_content_id(content_id)
        _check_scan(scan)
        if doc_id is not None and (not isinstance(doc_id, str) or not doc_id):
            raise _bad("a document id must be a non-empty string")
        with self._lock:
            if doc_id is None:
                doc_id = self._new_id()
            elif self._store.get(self._kind, doc_id) is not None:
                raise _bad(f"the document id {doc_id} is already in use")
            at = now_iso(self._clock)
            record = DocumentRecord(
                path=path,
                content_id=content_id,
                first_seen=Stamp(at=at, scan=scan),
                last_change=Change(kind="new", at=at, scan=scan),
                locations=[Location(path=path)],
            )
            self._store.upsert(self._kind, doc_id, dump_record(record))
            return doc_id

    def record_move(self, doc_id: str, new_path: str, *, scan: str) -> bool:
        """The same content now sits at another path. Close the old location, open the new one,
        set ``last_change`` to ``moved`` (``from`` = the old path). A missing document that
        reappears this way is present again. Nothing changes if the path is the current one."""
        _check_path(new_path)
        _check_scan(scan)

        def apply(doc: DocumentRecord, at: str) -> None:
            if doc.path == new_path:
                return
            old_path = doc.path
            _close_location(doc, at, scan)
            doc.locations.append(Location(path=new_path))
            doc.path = new_path
            doc.last_change = Change(kind="moved", at=at, scan=scan, from_=old_path)
            doc.missing = None

        return self._update(doc_id, apply, what="document")

    def record_modification(self, doc_id: str, new_content_id: str, *, scan: str) -> bool:
        """The file at the same path has new bytes. The old content id goes to ``versions``, the
        lineage (``doc_id``) stays, ``last_change`` becomes ``modified``. A missing document that
        reappears this way is present again. Nothing changes if the content id is the current one."""
        _check_content_id(new_content_id)
        _check_scan(scan)

        def apply(doc: DocumentRecord, at: str) -> None:
            if doc.content_id == new_content_id:
                return
            doc.versions.append(Version(content_id=doc.content_id, until=at, scan=scan))
            doc.content_id = new_content_id
            doc.last_change = Change(kind="modified", at=at, scan=scan)
            doc.missing = None

        return self._update(doc_id, apply, what="document")

    def mark_missing(self, doc_id: str, *, scan: str) -> bool:
        """The file is gone. Sticky: a document already missing keeps its first ``since``."""
        _check_scan(scan)

        def apply(doc: DocumentRecord, at: str) -> None:
            if doc.missing is None:
                doc.missing = Stamp(at=at, scan=scan)

        return self._update(doc_id, apply, what="document")

    def mark_present(self, doc_id: str, *, scan: str) -> bool:
        """The file is back where it was, with the same content. A plain operation: it only clears
        ``missing`` and leaves ``last_change`` alone. The scanner decides when to call it."""
        _check_scan(scan)

        def apply(doc: DocumentRecord, at: str) -> None:
            doc.missing = None

        return self._update(doc_id, apply, what="document")

    # -- fields and markers -------------------------------------------------------------------

    def set_field(self, doc_id: str, name: str, value: FieldValue) -> bool:
        """Set a field deduced from the file's location (source ``filename`` or ``path``). Any
        other source belongs to the content record. See ``provenance.place_field`` for the
        rules."""
        _check_location_field(name, value)

        def apply(doc: DocumentRecord, at: str) -> None:
            place_field(doc.fields, doc.proposals, name, value)

        return self._update(doc_id, apply, what="document")

    def set_marker(self, doc_id: str, name: str, value: bool) -> bool:
        """Set the ``excluded``, ``quarantined`` or ``trashed`` marker."""
        if name not in DOC_MARKERS:
            raise _bad(f"unknown document marker {name!r}", "Markers: " + ", ".join(DOC_MARKERS))

        def apply(doc: DocumentRecord, at: str) -> None:
            setattr(doc.markers, name, bool(value))

        return self._update(doc_id, apply, what="document")

    def set_prequal(
        self,
        doc_id: str,
        prequal: Prequal | None,
        fields: Sequence[tuple[str, FieldValue]] = (),
    ) -> bool:
        """Stamp the location-based pre-qualification of a document and set the ``fields`` it
        deduced, in one record line. ``None`` keeps the stamp."""
        for name, value in fields:
            _check_location_field(name, value)

        def apply(doc: DocumentRecord, at: str) -> None:
            for name, value in fields:
                place_field(doc.fields, doc.proposals, name, value)
            if prequal is not None:
                doc.prequal = prequal

        return self._update(doc_id, apply, what="document")


def _close_location(doc: DocumentRecord, at: str, scan: str) -> None:
    """Close the current location (the open one for ``doc.path``)."""
    for location in reversed(doc.locations):
        if location.until is None and location.path == doc.path:
            location.until = at
            location.scan = scan
            return


class ContentRepository(_Repository[ContentRecord]):
    """The content records of a base, keyed by ``content_id``."""

    def __init__(self, store: RecordStore, *, clock: Clock) -> None:
        super().__init__(store, RecordKind.content, ContentRecord, clock=clock)

    def ensure(self, content_id: str, *, size: int) -> ContentRecord:
        """The record of a content, created (with its ``size``) if it does not exist. An existing
        record is returned as it is, unless its ``size`` differs: the size is then repaired (a
        migrated record is created before its file is seen)."""
        _check_content_id(content_id)
        if size < 0:
            raise _bad("a size cannot be negative")
        with self._lock:
            existing = self.get(content_id)
            if existing is not None and existing.size == size:
                return existing
            if existing is not None:
                existing.size = size
                self._store.upsert(self._kind, content_id, dump_record(existing))
                return existing
            record = ContentRecord(size=size)
            self._store.upsert(self._kind, content_id, dump_record(record))
            return record

    def set_field(self, content_id: str, name: str, value: FieldValue) -> bool:
        """Set a field deduced from the content (any source but ``filename`` and ``path``). See
        ``provenance.place_field`` for the rules. A human value set here is shared by every
        document with this content."""
        _check_content_field(name, value)

        def apply(content: ContentRecord, at: str) -> None:
            place_field(content.fields, content.proposals, name, value)

        return self._update(content_id, apply, what="content")

    def set_failed(self, content_id: str, reason: str | None) -> bool:
        """Mark the content as impossible to extract or analyse (``None`` clears the marker). The
        same reason twice keeps the first ``at``."""
        if reason is not None and not reason:
            raise _bad("a reason is needed (or None to clear the marker)")

        def apply(content: ContentRecord, at: str) -> None:
            if reason is None:
                content.markers.failed = None
            elif content.markers.failed is None or content.markers.failed.reason != reason:
                content.markers.failed = Failure(reason=reason, at=at)

        return self._update(content_id, apply, what="content")

    def set_prequal(
        self,
        content_id: str,
        prequal: Prequal | None,
        fields: Sequence[tuple[str, FieldValue]] = (),
        embedded: dict[str, Any] | None = None,
    ) -> bool:
        """Stamp the content-based pre-qualification of a content, with the raw metadata read from
        the file itself and the ``fields`` deduced from it, in one record line. ``None`` keeps the
        stamp, or the metadata."""
        for name, value in fields:
            _check_content_field(name, value)

        def apply(content: ContentRecord, at: str) -> None:
            if embedded is not None:
                content.embedded = embedded
            for name, value in fields:
                place_field(content.fields, content.proposals, name, value)
            if prequal is not None:
                content.prequal = prequal

        return self._update(content_id, apply, what="content")


# -- reading -------------------------------------------------------------------------------------


def merged_fields(doc: DocumentRecord, content: ContentRecord | None) -> dict[str, FieldValue]:
    """The value of every field, from the document record and its content record.

    The strongest source wins (``provenance.DEFAULT_WEIGHTS``); a tie goes to the newest ``at``,
    then to the content record. The values are the ones held by the records, not copies.
    """
    merged: dict[str, FieldValue] = {}
    sources = [doc.fields] if content is None else [doc.fields, content.fields]
    for fields in sources:
        for name, candidate in fields.items():
            best = merged.get(name)
            if best is None or _ranks_at_least(candidate, best):
                merged[name] = candidate
    return merged


def _ranks_at_least(candidate: FieldValue, best: FieldValue) -> bool:
    if strength(candidate) != strength(best):
        return strength(candidate) > strength(best)
    return parse_iso(candidate.at) >= parse_iso(best.at)
