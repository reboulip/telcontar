"""Personal data in a text: e-mails, phones and IBANs by pattern, persons by precomputed spans.

``find`` is deterministic and needs no model. Persons are found by the tier-0 model during
analysis, which writes the spans to a sidecar next to the cached text (``<hex>.pii.json``,
``{"producer": ..., "spans": [[start, end, "person", score], ...]}``, offsets into the whole cached
text). This module only reads that file: ``load_person_spans`` gives ``None`` when it is missing or
unreadable, and the caller must then fail closed.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from telcontar.core.repository.jsonl import write_atomic

CLASSES = ("email", "phone", "iban", "person")
MASKS = {"email": "[EMAIL]", "phone": "[PHONE]", "iban": "[IBAN]", "person": "[PERSON]"}

_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
_IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,3})?\b")
# International (+33 1 99 00 12 34, 0033...) or national with a leading 0 (01 99 00 12 34).
_PHONE = re.compile(
    r"(?<![\w+])(?:(?:\+|00)\d{1,3}|0)[ .-]?\(?\d{1,4}\)?(?:[ .-]?\d{2,4}){2,4}(?!\w)"
)


@dataclass(frozen=True)
class Span:
    cls: str
    start: int
    end: int


def _iban_ok(value: str) -> bool:
    raw = value.replace(" ", "")
    if not 15 <= len(raw) <= 34:
        return False
    moved = raw[4:] + raw[:4]
    return int("".join(str(int(char, 36)) for char in moved)) % 97 == 1


def _phone_ok(value: str) -> bool:
    return 9 <= sum(char.isdigit() for char in value) <= 15


def find(text: str, scanned: bool = False) -> list[Span]:
    """The e-mail, IBAN (mod-97 checked) and phone spans of ``text``, without overlaps. In a
    ``scanned`` text one misread character breaks the check: the shape of an IBAN is enough."""
    found = [Span("email", m.start(), m.end()) for m in _EMAIL.finditer(text)]
    found += [
        Span("iban", m.start(), m.end()) for m in _IBAN.finditer(text) if scanned or _iban_ok(m[0])
    ]
    found += [Span("phone", m.start(), m.end()) for m in _PHONE.finditer(text) if _phone_ok(m[0])]
    return disjoint(found)


def disjoint(spans: list[Span]) -> list[Span]:
    """Sorted spans where a later one that overlaps an earlier (or longer) one is dropped."""
    kept: list[Span] = []
    for span in sorted(spans, key=lambda s: (s.start, -(s.end - s.start))):
        if not kept or span.start >= kept[-1].end:
            kept.append(span)
    return kept


def mask(text: str, spans: list[Span]) -> str:
    """``text`` with each span replaced by the mask of its class (``spans`` must be disjoint)."""
    out: list[str] = []
    position = 0
    for span in spans:
        out += [text[position : span.start], MASKS[span.cls]]
        position = span.end
    out.append(text[position:])
    return "".join(out)


def write_person_spans(path: Path, spans: list[tuple[int, int, float]], producer: str) -> None:
    """Store the person spans (``start, end, score``) of a cached text next to it. They must cover
    the whole text: ``load_person_spans`` treats the file as complete."""
    payload = {"producer": producer, "spans": [[s, e, "person", score] for s, e, score in spans]}
    write_atomic(path, json.dumps(payload).encode("utf-8"))


def load_person_spans(path: Path) -> list[Span] | None:
    """The person spans of a cached text, or ``None`` when no valid sidecar exists."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return [Span("person", int(row[0]), int(row[1])) for row in data["spans"]]
    except OSError, ValueError, KeyError, TypeError, IndexError:
        return None
