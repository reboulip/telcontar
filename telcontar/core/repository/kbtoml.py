"""``.tct/kb.toml`` (schema v1): the identity and settings of a base.

The file is shared with the directory, so a colleague or a newer telcontar may have edited it:
unknown keys survive a rewrite (``update_kb_toml``), a newer ``schema`` is not an error here (the
caller opens the base read-only), and a missing or malformed identity raises ``kb_invalid``.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import tomlkit
from tomlkit.toml_document import TOMLDocument

from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.ids import is_ulid
from telcontar.core.repository.jsonl import write_atomic
from telcontar.core.repository.layout import Layout
from telcontar.core.tomlfile import load_toml_document, read_toml

SCHEMA_VERSION = 1
DEFAULT_PROFILE = "generic"


MIN_TRASH_DAYS = 30
"""The app deletes nothing younger, whatever ``kb.toml`` or a stolen app session asks (ADR-47)."""


@dataclass(frozen=True)
class KbSettings:
    """The values of ``kb.toml`` that the core uses."""

    kb_id: str
    name: str
    created: str
    profile: str = DEFAULT_PROFILE
    schema: int = SCHEMA_VERSION
    portable: bool = False
    lang: str | None = None
    cap_tokens: int = 0
    warn_ratio: float = 0.8
    created_by: str = ""
    approval_mode: str | None = None
    """Only ever makes approval stricter than the user setting (see ``core/approval.py``)."""
    egress_mode: str | None = None
    """``[egress] mode`` of the base: ``local_only`` makes egress stricter than the user setting."""
    allowlist_dirs: tuple[str, ...] = ()
    """``[egress] allowlist_dirs``: base-relative folders (``/`` separated) whose content may leave.
    Empty means no restriction."""
    discovery_ratio: float = 0.10
    """``[discovery] sample_ratio``: the share of the documents read in one discovery round."""
    discovery_cap: int = 30
    """``[discovery] sample_cap``: the most documents in one round."""
    trash_days: int = 60
    """``[trash] remind_days``: the app offers to empty the trash of files there for longer
    (``MIN_TRASH_DAYS`` at least). 0: never."""


def _invalid(path: Path, why: str) -> TctError:
    return TctError(
        ErrorCode.kb_invalid,
        f"{path.name} is not a valid base file: {why}",
        f"Check {path}; the base id is set by kb.init and never changes.",
    )


def read_kb_toml(path: Path) -> KbSettings:
    """Read a ``kb.toml``. Raise ``kb_invalid`` for bad TOML, a bad id or a missing key."""
    data = read_toml(path, error_code=ErrorCode.kb_invalid)
    kb_id = data.get("id")
    if not is_ulid(kb_id):
        raise _invalid(path, "`id` is missing or is not a valid ULID")
    schema = data.get("schema")
    if not isinstance(schema, int) or isinstance(schema, bool) or schema < 1:
        raise _invalid(path, "`schema` is missing or is not a positive integer")
    name, created = data.get("name"), data.get("created")
    if not isinstance(name, str) or not isinstance(created, str):
        raise _invalid(path, "`name` and `created` must be strings")
    budget = _table(data, "budget")
    tct = _table(data, "tct")
    egress = _table(data, "egress")
    allowed = egress.get("allowlist_dirs")
    discovery = _table(data, "discovery")
    lang = data.get("lang")
    return KbSettings(
        kb_id=str(kb_id),
        name=name,
        created=created,
        profile=str(data.get("profile", DEFAULT_PROFILE)),
        schema=schema,
        portable=bool(data.get("portable", False)),
        lang=lang if isinstance(lang, str) else None,
        cap_tokens=_as_int(budget.get("cap_tokens"), 0),
        warn_ratio=_as_float(budget.get("warn_ratio"), 0.8),
        created_by=str(tct.get("created_by", "")),
        approval_mode=data["approval_mode"] if isinstance(data.get("approval_mode"), str) else None,
        egress_mode=egress["mode"] if isinstance(egress.get("mode"), str) else None,
        allowlist_dirs=tuple(str(d) for d in allowed) if isinstance(allowed, list) else (),
        discovery_ratio=min(1.0, max(0.01, _as_float(discovery.get("sample_ratio"), 0.10))),
        discovery_cap=min(200, max(1, _as_int(discovery.get("sample_cap"), 30))),
        trash_days=max(MIN_TRASH_DAYS, days)
        if (days := _as_int(_table(data, "trash").get("remind_days"), 60)) > 0
        else 0,
    )


def _table(data: dict[str, Any], key: str) -> dict[str, Any]:
    value = data.get(key)
    return value if isinstance(value, dict) else {}


def _as_int(value: Any, default: int) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else default


def _as_float(value: Any, default: float) -> float:
    return (
        float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else default
    )


def create_kb_toml(layout: Layout, settings: KbSettings) -> None:
    """Write a new ``kb.toml`` inside ``.tct/`` (atomically)."""
    document = tomlkit.document()
    document["schema"] = settings.schema
    document["id"] = settings.kb_id
    document["name"] = settings.name
    document["created"] = settings.created
    document["profile"] = settings.profile
    if settings.lang is not None:
        document["lang"] = settings.lang
    document["portable"] = settings.portable
    budget = tomlkit.table()
    budget["cap_tokens"] = settings.cap_tokens
    budget["warn_ratio"] = settings.warn_ratio
    document["budget"] = budget
    tct = tomlkit.table()
    tct["created_by"] = settings.created_by
    document["tct"] = tct
    write_atomic(layout.kb_toml, tomlkit.dumps(document).encode("utf-8"))


def update_kb_toml(path: Path, changes: dict[str, Any]) -> TOMLDocument:
    """Rewrite top-level keys of a ``kb.toml`` (``None`` removes one); comments, order and unknown
    keys survive."""
    document = load_toml_document(path, error_code=ErrorCode.kb_invalid)
    for key, value in changes.items():
        if value is None:
            document.pop(key, None)
        else:
            document[key] = value
    write_atomic(path, tomlkit.dumps(document).encode("utf-8"))
    return document
