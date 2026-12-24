"""Helpers for ``state.db`` tests: a populated set of records and a way to open a ``StateDB``."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from telcontar.core.provenance import FieldSource
from telcontar.core.repository.ignore import IgnoreMatcher
from telcontar.core.state.db import StateDB
from tests.support.clock import FakeClock
from tests.support.documents import SCAN_1, SCAN_2, Repos, content_id
from tests.support.documents import field as field_value


@dataclass
class Populated:
    """What ``populate`` wrote: doc ids by role, and the content ids it used."""

    docs: dict[str, str] = field(default_factory=dict)
    contents: dict[str, str] = field(default_factory=dict)


def populate(repos: Repos, *, extra: int = 0) -> Populated:
    """A small base with every kind of lineage, in two scans.

    Scan 1 creates ``plain``, ``twin_a``/``twin_b`` (same content), ``to_move``, ``to_edit``,
    ``to_lose``. Scan 2 moves ``to_move``, edits ``to_edit`` (old content goes to ``versions``) and
    marks ``to_lose`` missing. Fields, markers, an embedded block, a failed marker and pre-qualification
    stamps are set on some of them. ``extra`` adds that many more plain documents (more shards).
    """
    out = Populated()
    paths = {
        "plain": ("contracts/alpha.pdf", "plain"),
        "twin_a": ("reports/beta.docx", "twin"),
        "twin_b": ("reports/copy of beta.docx", "twin"),
        "to_move": ("inbox/gamma.txt", "move"),
        "to_edit": ("notes/delta.md", "edit"),
        "to_lose": ("old/epsilon.txt", "lose"),
    }
    docs, contents = repos.docs, repos.contents
    with repos.store.batch():
        for role, (path, seed) in paths.items():
            cid = out.contents.setdefault(seed, content_id(seed))
            contents.ensure(cid, size=100 + len(seed))
            out.docs[role] = docs.create(path, cid, scan=SCAN_1)
        for number in range(extra):
            cid = content_id(f"extra-{number}")
            contents.ensure(cid, size=10 + number)
            out.docs[f"extra{number}"] = docs.create(f"extra/file {number}.txt", cid, scan=SCAN_1)
    repos.clock.advance(minutes=5)
    with repos.store.batch():
        docs.record_move(out.docs["to_move"], "archive/gamma.txt", scan=SCAN_2)
        new_edit = content_id("edit-v2")
        out.contents["edit-v2"] = new_edit
        contents.ensure(new_edit, size=222)
        docs.record_modification(out.docs["to_edit"], new_edit, scan=SCAN_2)
        docs.mark_missing(out.docs["to_lose"], scan=SCAN_2)
        docs.set_marker(out.docs["plain"], "excluded", True)
        docs.set_field(
            out.docs["plain"],
            "title",
            field_value("Alpha", FieldSource.filename, content=out.contents["plain"]),
        )
        contents.set_field(
            out.contents["plain"],
            "author",
            field_value({"name": "Ada"}, FieldSource.fulltext, content=out.contents["plain"]),
        )
        contents.set_field(
            out.contents["plain"],
            "date",
            field_value(
                "2026-01-02",
                FieldSource.embedded,
                content=out.contents["plain"],
                prompt_version="p1",
            ),
        )
        contents.set_prequal(
            out.contents["plain"], None, embedded={"title": "Alpha deck", "author": "Ada"}
        )
        contents.set_failed(out.contents["lose"], "unreadable")
    return out


def open_state(
    repos: Repos,
    path: Path,
    *,
    clock: FakeClock | None = None,
    ignore: Callable[[], IgnoreMatcher] | None = None,
) -> StateDB:
    """A ``StateDB`` over the records of ``repos``. By default ``.tctignore`` is read from the
    base root (the parent of ``.tct``)."""
    root = repos.layout.root
    return StateDB.open(
        path,
        layout=repos.layout,
        records=repos.store,
        clock=clock or repos.clock,
        ignore=ignore or (lambda: IgnoreMatcher.load(root)),
    )
