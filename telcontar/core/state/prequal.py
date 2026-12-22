"""L1 pre-qualification: what a file's name, folders and own metadata already tell (MEC-03/04).

The scanner calls ``prequalify`` once per scan, after the records and the projection are up to
date. It makes cheap, deterministic, profile-agnostic deductions (no model, no network, nothing
sent anywhere) and records them with their provenance (ADR-32). Three field names exist at this
level: ``title``, ``author`` and ``date``.

**Where a deduction is stored** (ADR-24: a copy of a file has the same bytes but another name).

* From the *file name* (source ``filename``) and from the *folder names* (source ``path``): on the
  **document** record, because they depend on where the file is. Each document keeps its own.
* From the file's *embedded metadata* (source ``embedded``): on the **content** record, shared by
  every document with the same bytes. The raw metadata is kept as ``content.embedded``.

**Confidence** (the field-value ``confidence``, a plain table; the source weights of
``provenance.DEFAULT_WEIGHTS`` decide which source wins when two disagree):

=============  =====  ======  =====
source         title  author  date
=============  =====  ======  =====
``filename``   0.5    -       0.6
``path``       0.4    -       0.5
``embedded``   0.8    0.7     0.8
=============  =====  ======  =====

A field name holds one value per record, and a rescan must not flip it, so ``filename`` and
``path`` never both write the same field of a document: the more confident one wins and the other
is not written (a folder title is a fallback for a file whose own name says nothing).

**Dates** are ISO prefixes as far as the text is precise: ``YYYY``, ``YYYY-MM`` or ``YYYY-MM-DD``.
From embedded metadata the date is the date part of ``created`` (UTC) only; ``modified`` is not a
date of the document. ``find_date`` reads ``2026-03-14``, ``2026_03_14``, ``20260314``,
``14.03.2026`` (when the day cannot be read as a month, or both are equal; an ambiguous
``03-04-2026`` gives its year only), ``2026-03`` and ``2026``. Month names are not read.

**Titles** come from the file name without its extension, after dropping dates, version tokens
(``v2``, ``version 3``, ``rev 1``), status words (``final``, ``draft``, ``brouillon``,
``entwurf``...) and copy markers (``copy``, ``copie``, ``kopie``, ``copy of``, ``(2)``) in English,
French and German. A generic name (``IMG_1234``, ``Doc1``, ``scan``, ``Screenshot...``) gives no
title. Embedded titles and authors that are tool defaults (``User``, ``Document1``,
``Microsoft Word - x.doc``...) are rejected by ``is_placeholder``; the raw metadata keeps them.

**Idempotency.** The sweep may run twice for one scan (a crash replays it) and must write nothing
the second time, nor in a scan that changed nothing. It writes a field only if the value differs
(``place_field`` ignores ``at``), a stamp only if the stored producer differs, and it selects only
the records that need it (see ``_Sweep``). Pre-qualification never touches ``last_change``,
``missing`` or the file state. When a document moves and a rule stops firing, the old deduced
value stays: there is no way to remove a field (accepted limit).

``PREQUAL_PRODUCER`` (``tct-prequal@1``) names the rules. Changing them means bumping the number:
every record then counts as unstamped and is processed again.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any, TypeVar

from telcontar.core.clock import now_iso
from telcontar.core.documents import ContentRepository, DocumentRepository, Prequal
from telcontar.core.errors import TctError
from telcontar.core.extraction.embedded import read_embedded
from telcontar.core.provenance import Basis, FieldSource, FieldValue
from telcontar.core.state.scan import PrequalContext, PrequalOutcome
from telcontar.core.state.status import PREQUAL_PRODUCER

logger = logging.getLogger(__name__)

PRODUCER = PREQUAL_PRODUCER
CHUNK = 200
"""Records written per lock hold (one ``records.batch()``)."""
CONTENT_CHUNK = 50
"""Files read before their results are written."""

FIELD_NAMES = ("title", "author", "date")

CONFIDENCE: Mapping[tuple[FieldSource, str], float] = {
    (FieldSource.filename, "title"): 0.5,
    (FieldSource.filename, "date"): 0.6,
    (FieldSource.path, "title"): 0.4,
    (FieldSource.path, "date"): 0.5,
    (FieldSource.embedded, "title"): 0.8,
    (FieldSource.embedded, "author"): 0.7,
    (FieldSource.embedded, "date"): 0.8,
}
"""The confidence of every deduction this level makes."""


@dataclass(frozen=True)
class Deduction:
    """One value deduced for one field, before it is given a basis and a time."""

    name: str
    value: str
    source: FieldSource

    @property
    def confidence(self) -> float:
        return CONFIDENCE[(self.source, self.name)]


# -- dates ----------------------------------------------------------------------------------------

_YEAR = r"(?:19|20)\d{2}"
_ISO_FULL = re.compile(rf"(?<!\d)({_YEAR})([-_.]?)(\d{{2}})\2(\d{{2}})(?!\d)")
_DAY_FIRST = re.compile(rf"(?<!\d)(\d{{2}})([-_.])(\d{{2}})\2({_YEAR})(?!\d)")
_YEAR_MONTH = re.compile(rf"(?<!\d)({_YEAR})[-_.](\d{{2}})(?!\d)")
_YEAR_ONLY = re.compile(rf"(?<!\d)({_YEAR})(?!\d)")


def _valid_date(year: int, month: int, day: int) -> bool:
    try:
        date(year, month, day)
    except ValueError:
        return False
    return True


def find_date(text: str) -> str | None:
    """The date a name states, as ``YYYY-MM-DD``, ``YYYY-MM`` or ``YYYY``; ``None`` if none.

    The most precise reading wins, then the leftmost. A day-first date (``14.03.2026``) is read
    when it is unambiguous: the first number is above 12, or the second is (a month-first
    ``03-14-2026``), or both are equal. An ambiguous one (``03-04-2026``) gives its year only.
    """
    for found in _ISO_FULL.finditer(text):
        year, month, day = int(found[1]), int(found[3]), int(found[4])
        if _valid_date(year, month, day):
            return f"{year:04d}-{month:02d}-{day:02d}"
    for found in _DAY_FIRST.finditer(text):
        first, second, year = int(found[1]), int(found[3]), int(found[4])
        if first > 12 or first == second:
            month, day = second, first
        elif second > 12:
            month, day = first, second
        else:
            return f"{year:04d}"  # 03-04-2026: 3 April or March 4th, only the year is certain
        if _valid_date(year, month, day):
            return f"{year:04d}-{month:02d}-{day:02d}"
    for found in _YEAR_MONTH.finditer(text):
        if 1 <= int(found[2]) <= 12:
            return f"{int(found[1]):04d}-{int(found[2]):02d}"
    found_year = _YEAR_ONLY.search(text)
    return f"{int(found_year[1]):04d}" if found_year else None


def strip_dates(text: str) -> str:
    """``text`` with every date-like token replaced by a space."""
    for pattern in (_ISO_FULL, _DAY_FIRST, _YEAR_MONTH, _YEAR_ONLY):
        text = pattern.sub(" ", text)
    return text


# -- titles ---------------------------------------------------------------------------------------

_VERSION_WORDS = frozenset({"version", "ver", "rev", "revision", "révision", "fassung"})
_STATUS_WORDS = frozenset(
    {
        "final",
        "finale",
        "draft",
        "brouillon",
        "definitif",
        "définitif",
        "entwurf",
        "endfassung",
    }
)
_COPY_WORDS = frozenset({"copy", "copie", "kopie"})
_COPY_PREFIXES = frozenset({("copy", "of"), ("copie", "de"), ("copie", "du"), ("kopie", "von")})
_VERSION_TOKEN = re.compile(r"v\d+(?:[.,]\d+)*", re.IGNORECASE)
_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
_COUNTER = re.compile(r"[(\[]\d+[)\]]")
_PAREN_WORD = re.compile(r"[(\[]([^()\[\]]+)[)\]]")
_PUNCT_ONLY = re.compile(r"[\W_]+")

_GENERIC_NAME = re.compile(
    r"""(?:img|dsc|dscn|dscf|pic|pict|picture|image|photo|foto|bild|scan|scanned|scanner|
        document|doc|docs|dokument|untitled|unbenannt|sans[ ]titre|sans[ ]nom|nouveau[ ]document|
        new[ ]document|neues[ ]dokument|file|fichier|datei|attachment|anhang|download|export|
        capture|temp|tmp|test|presentation|présentation|präsentation|new|nouveau|neu|copy|copie|
        kopie|noname|no[ ]name)(?:\s*\d)*""",  # not (\s*\d+)*: that backtracks exponentially
    re.VERBOSE,
)
_GENERIC_PREFIX = re.compile(
    r"(?:screenshot|screen[ ]shot|capture[ ]d.écran|bildschirmfoto|whatsapp)\b.*"
)
_HEX_NAME = re.compile(r"[0-9a-f]{16,}")

_GENERIC_FOLDERS = frozenset(
    {
        "doc",
        "docs",
        "document",
        "documents",
        "files",
        "fichiers",
        "dateien",
        "archive",
        "archives",
        "archiv",
        "scans",
        "scan",
        "misc",
        "miscellaneous",
        "divers",
        "sonstiges",
        "various",
        "other",
        "autres",
        "download",
        "downloads",
        "téléchargements",
        "desktop",
        "bureau",
        "schreibtisch",
        "new folder",
        "nouveau dossier",
        "neuer ordner",
        "inbox",
        "tmp",
        "temp",
        "backup",
        "old",
        "images",
        "pictures",
        "photos",
        "bilder",
        "fotos",
        "pdf",
        "data",
        "my documents",
        "mes documents",
        "eigene dateien",
    }
)


def _fold(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def _is_noise(token: str) -> bool:
    low = token.casefold()
    return (
        low in _STATUS_WORDS
        or low in _COPY_WORDS
        or low in _VERSION_WORDS
        or _VERSION_TOKEN.fullmatch(token) is not None
        or _COUNTER.fullmatch(token) is not None
        or (_PAREN_WORD.fullmatch(token) is not None and _fold(token)[1:-1] in _COPY_WORDS)
        or _PUNCT_ONLY.fullmatch(token) is not None
    )


def _trim_tokens(tokens: list[str]) -> list[str]:
    """Drop copy, version and status words and stray punctuation from both ends."""
    tokens = list(tokens)
    changed = True
    while tokens and changed:
        changed = False
        if len(tokens) >= 2 and tuple(_fold(token) for token in tokens[:2]) in _COPY_PREFIXES:
            del tokens[:2]
            changed = True
        elif _PUNCT_ONLY.fullmatch(tokens[0]):
            del tokens[0]
            changed = True
        elif _is_noise(tokens[-1]):
            tokens.pop()
            changed = True
        elif (
            len(tokens) >= 2
            and _NUMBER.fullmatch(tokens[-1])
            and (_fold(tokens[-2]) in _VERSION_WORDS or _fold(tokens[-2]) in _COPY_WORDS)
        ):
            del tokens[-2:]
            changed = True
    return tokens


def is_generic_title(title: str) -> bool:
    """True for a name that says nothing (``IMG_1234``, ``Doc1``, ``scan``, a hash...)."""
    folded = _fold(title)
    if sum(1 for ch in folded if ch.isalpha()) < 2:
        return True
    return (
        _GENERIC_NAME.fullmatch(folded) is not None
        or _GENERIC_PREFIX.fullmatch(folded) is not None
        or _HEX_NAME.fullmatch(folded.replace(" ", "")) is not None
    )


def title_from_name(name: str) -> str | None:
    """A title from a name without its extension (a file stem or a folder name), or ``None``.

    Dates go first; then ``_`` becomes a space (and ``-`` and ``.`` too when the name has no
    space at all: ``contract-alpha_v2`` reads ``contract alpha``); then copy, version and status
    words and loose punctuation are trimmed from both ends; a generic result gives ``None``.
    """
    text = strip_dates(name).strip()
    if not re.search(r"\s", text):
        text = re.sub(r"[_.\-]+", " ", text)
    else:
        text = text.replace("_", " ")
    title = " ".join(_trim_tokens(text.split()))
    title = title.strip(" -–—_.,;:")
    return None if not title or is_generic_title(title) else title


def _stem(name: str) -> str:
    """A file name without its extension: the last ``.xxx`` of 1 to 5 letters or digits that
    holds a letter (so ``notes 2026.03.14`` keeps its date)."""
    stem, dot, extension = name.rpartition(".")
    if (
        dot
        and stem
        and 1 <= len(extension) <= 5
        and extension.isalnum()
        and any(ch.isalpha() for ch in extension)
    ):
        return stem
    return name


# -- folders --------------------------------------------------------------------------------------

_MONTH_FOLDER = re.compile(r"(0[1-9]|1[0-2])")


def folder_date(folders: Sequence[str]) -> str | None:
    """The date of the deepest folder that has one. A year folder followed by a two-digit month
    folder (``2026/03``) reads ``2026-03``."""
    for index in range(len(folders) - 1, -1, -1):
        found = find_date(folders[index])
        if found is None:
            continue
        if len(found) == 4 and index + 1 < len(folders):
            month = _MONTH_FOLDER.fullmatch(folders[index + 1].strip())
            if month and strip_dates(folders[index]).strip(" -_.") == "":
                return f"{found}-{month[1]}"
        return found
    return None


def folder_title(folders: Sequence[str]) -> str | None:
    """A title from the deepest folder whose name says something: not a date, not a generic
    word (``scans``, ``Documents``, ``Downloads``...)."""
    for name in reversed(folders):
        if _fold(name) in _GENERIC_FOLDERS:
            continue
        title = title_from_name(name)
        if title is not None and _fold(title) not in _GENERIC_FOLDERS:
            return title
    return None


# -- the rules ------------------------------------------------------------------------------------


def deduce_from_location(rel: str) -> list[Deduction]:
    """The ``title`` and ``date`` deductions for a base-relative path (``/`` separated).

    The file name decides first (source ``filename``); the folders fill in what the name does not
    say (source ``path``). At most one deduction per field name, ``title`` before ``date``.
    """
    parts = [part for part in rel.split("/") if part]
    if not parts:
        return []
    *folders, name = parts
    stem = _stem(name)
    found: list[Deduction] = []
    title = title_from_name(stem)
    if title is not None:
        found.append(Deduction("title", title, FieldSource.filename))
    else:
        from_folder = folder_title(folders)
        if from_folder is not None:
            found.append(Deduction("title", from_folder, FieldSource.path))
    when = find_date(stem)
    if when is not None:
        found.append(Deduction("date", when, FieldSource.filename))
    else:
        from_folder_date = folder_date(folders)
        if from_folder_date is not None:
            found.append(Deduction("date", from_folder_date, FieldSource.path))
    return found


_PLACEHOLDERS = frozenset(
    {
        "user",
        "utilisateur",
        "benutzer",
        "admin",
        "administrator",
        "administrateur",
        "owner",
        "microsoft office user",
        "untitled",
        "unbenannt",
        "sans titre",
        "titre du document",
        "powerpoint presentation",
        "présentation powerpoint",
        "powerpoint-präsentation",
        "powerpoint präsentation",
    }
)
_PLACEHOLDER_PATTERNS = (
    re.compile(r"(?:document|dokument)\s*\d+"),
    re.compile(r"(?:untitled|unbenannt|sans titre)\s*\d+"),
    re.compile(r"(?:presentation|présentation|präsentation)\s*\d+"),
    re.compile(r"microsoft (?:word|excel|powerpoint) - .*"),
)


def is_placeholder(value: str) -> bool:
    """True if an Office/PDF property is a tool default rather than something a person wrote:
    ``User``, ``Utilisateur``, ``Benutzer``, ``admin``, ``Administrator``, ``Owner``,
    ``Microsoft Office User``, ``Document1``, ``PowerPoint Presentation`` (and its French and
    German names), ``Untitled``, ``Unbenannt``, ``Sans titre``, ``Titre du document``,
    ``Microsoft Word - x``. Case, accents of composed forms and spaces around do not matter."""
    folded = _fold(value)
    return (
        not folded
        or folded in _PLACEHOLDERS
        or any(pattern.fullmatch(folded) for pattern in _PLACEHOLDER_PATTERNS)
    )


def _real_text(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    text = " ".join(value.split())
    return None if not text or is_placeholder(text) else text


def deduce_from_embedded(embedded: Mapping[str, Any]) -> list[Deduction]:
    """The ``title``, ``author`` and ``date`` deductions for raw embedded metadata.

    Placeholders are dropped. The date is the date part of ``created`` (the file's own creation
    time, UTC), if it is a real date.
    """
    found: list[Deduction] = []
    title = _real_text(embedded.get("title"))
    if title is not None:
        found.append(Deduction("title", title, FieldSource.embedded))
    author = _real_text(embedded.get("author"))
    if author is not None:
        found.append(Deduction("author", author, FieldSource.embedded))
    created = embedded.get("created")
    if isinstance(created, str) and len(created) >= 10:
        try:
            when = date.fromisoformat(created[:10])
        except ValueError:
            when = None
        if when is not None:
            found.append(Deduction("date", when.isoformat(), FieldSource.embedded))
    return found


def field_value(deduction: Deduction, *, content_id: str, at: str) -> FieldValue:
    """The stored form of a deduction: value, source, confidence and a basis that names the
    content it was derived for (no profile, taxonomy or prompt: this level knows none)."""
    return FieldValue(
        value=deduction.value,
        source=deduction.source,
        confidence=deduction.confidence,
        basis=Basis(content_id=content_id),
        producer=PRODUCER,
        at=at,
    )


# -- the sweep ------------------------------------------------------------------------------------

T = TypeVar("T")


def _chunks(items: Sequence[T], size: int) -> Iterator[Sequence[T]]:
    for start in range(0, len(items), size):
        yield items[start : start + size]


def prequalify(pq: PrequalContext) -> PrequalOutcome:
    """The scanner's pre-qualification hook (phase 5): one idempotent sweep. See ``_Sweep``."""
    return _Sweep(pq).run()


class _Sweep:
    """Pre-qualify what needs it, in two steps, writing only differences.

    1. **Documents.** The live documents (neither missing nor ignored) that have no stamp of the
       current producer, or whose last change was made by this scan (new, moved, modified: their
       name or content is not the one that was deduced from). Their ``filename`` and ``path``
       deductions are written, and the document is stamped if it was not.
    2. **Contents.** The contents that have no stamp of the current producer and at least one live
       document. The file is opened once (through any live document of that content), its embedded
       metadata is read and stored, its ``embedded`` deductions are written and the content is
       stamped. A file that cannot be read for now (``OSError``) leaves the content unstamped: the
       next scan tries again. An unreadable format, an encrypted or corrupt file, or a file over
       the size caps gives no facts and the content is stamped all the same (no reopening).

    Neither step touches ``last_change`` or ``missing``. Both are replayable: after a crash the
    unfinished records are selected again, finished ones are no-ops. ``prequalified`` counts the
    documents on which a line was written by *this* call.
    """

    def __init__(self, pq: PrequalContext) -> None:
        self._kb = pq.kb
        self._source = pq.source
        self._scan_id = pq.scan_id
        self._ctx = pq.ctx
        self._docs = DocumentRepository(pq.kb.records, clock=pq.ctx.now)
        self._contents = ContentRepository(pq.kb.records, clock=pq.ctx.now)
        self._at = now_iso(pq.ctx.now)

    def run(self) -> PrequalOutcome:
        prequalified = self._documents()
        reads = self._contents_step()
        # One fsync for the whole sweep: after a power cut, what is lost is unstamped and redone.
        with self._ctx.write_lock():
            self._kb.records.sync()
        return PrequalOutcome(prequalified=prequalified, embedded_reads=reads)

    # -- documents ------------------------------------------------------------------------------

    def _documents(self) -> int:
        rows = self._kb.state.query(
            "SELECT doc_id, content_id, path, prequal_producer FROM documents "
            "WHERE missing_since IS NULL AND ignored = 0 AND (prequal_producer IS NOT ? "
            "OR (last_change_scan = ? AND last_change_kind IN ('new', 'moved', 'modified'))) "
            "ORDER BY doc_id",
            (PRODUCER, self._scan_id),
        )
        written = done = 0
        for chunk in _chunks(rows, CHUNK):
            with self._ctx.write_lock():
                with self._kb.records.batch():
                    for row in chunk:
                        written += self._qualify_document(
                            row["doc_id"], row["content_id"], row["path"], row["prequal_producer"]
                        )
            done += len(chunk)
            self._ctx.progress(done, len(rows))
        return written

    def _qualify_document(
        self, doc_id: str, content_id: str, path: str, stamp_producer: str | None
    ) -> int:
        fields = self._values(deduce_from_location(path), content_id)
        stamp = None if stamp_producer == PRODUCER else self._stamp()
        return 1 if self._docs.set_prequal(doc_id, stamp, fields) else 0

    def _stamp(self) -> Prequal:
        return Prequal(producer=PRODUCER, at=self._at)

    def _values(self, found: list[Deduction], content_id: str) -> list[tuple[str, FieldValue]]:
        return [(d.name, field_value(d, content_id=content_id, at=self._at)) for d in found]

    # -- contents -------------------------------------------------------------------------------

    def _contents_step(self) -> int:
        rows = self._kb.state.query(
            "SELECT c.content_id AS content_id, c.size AS size, d.path AS path "
            "FROM contents c JOIN documents d ON d.content_id = c.content_id "
            "WHERE c.prequal_producer IS NOT ? AND d.missing_since IS NULL AND d.ignored = 0 "
            "ORDER BY c.content_id, d.doc_id",
            (PRODUCER,),
        )
        wanted: dict[str, tuple[int, list[str]]] = {}
        for row in rows:
            wanted.setdefault(row["content_id"], (int(row["size"]), []))[1].append(row["path"])
        reads = 0
        done = 0
        for chunk in _chunks(list(wanted.items()), CONTENT_CHUNK):
            results: list[tuple[str, dict[str, str | None] | None]] = []
            for content_id, (size, paths) in chunk:
                readable, facts, opened = self._read(content_id, size, paths)
                reads += opened
                if readable:
                    results.append((content_id, facts))
            with self._ctx.write_lock():
                with self._kb.records.batch():
                    for content_id, facts in results:
                        self._qualify_content(content_id, facts)
            done += len(chunk)
            self._ctx.progress(done, len(wanted))
        return reads

    def _read(
        self, content_id: str, size: int, paths: Sequence[str]
    ) -> tuple[bool, dict[str, str | None] | None, int]:
        """Read the embedded metadata of one content through the first of its files that opens.
        Return ``(readable, facts, files opened)``: ``readable`` is False when no file could be
        read (the content stays unstamped)."""
        opened = 0
        for rel in paths:
            try:
                with self._source.open(rel) as stream:
                    opened += 1
                    stream.seek(0, 2)
                    length = stream.tell()
                    if length != size:
                        logger.warning(
                            "a file of content %s changed since it was hashed; "
                            "it is read again at the next scan",
                            content_id,
                        )
                        continue
                    stream.seek(0)
                    return True, read_embedded(stream, rel.rpartition("/")[2]), opened
            except (OSError, TctError) as exc:
                reason = exc.strerror if isinstance(exc, OSError) else str(exc.code)
                logger.warning(
                    "a file of content %s could not be read for pre-qualification (%s: %s); "
                    "it is tried again at the next scan",
                    content_id,
                    type(exc).__name__,
                    reason or "unreadable",
                )
        return False, None, opened

    def _qualify_content(self, content_id: str, facts: dict[str, str | None] | None) -> None:
        record = self._contents.get(content_id)
        if record is None:
            return
        fields = self._values(deduce_from_embedded(facts), content_id) if facts else []
        stamped = record.prequal is not None and record.prequal.producer == PRODUCER
        self._contents.set_prequal(
            content_id,
            None if stamped else self._stamp(),
            fields,
            None if facts is None else dict(facts),
        )
