"""The identity sheet of a base, stored in records and shown in the root ``README.md``.

The sheet lives in the records (``sheet`` kind: ``v<N>`` versions and one ``readme`` pointer), so it
survives a rebuild of ``state.db`` and travels with the folder. The README is a rendering of it.
Rules (Q-12, ADR-37):

* The markers are the standing consent. A README without them is never touched; a README the user
  deleted is not made again; a missing one is created once, never over an existing file.
* An edit inside the block is read back as a confirmation by the user. It is read back against the
  version that was *rendered* (the pointer), never against the latest version: after a crash between
  saving a version and writing the README, the new version is not mistaken for a person's edit.
* The pointer moves only after the README was written.
* No temporary file sits in the user's folder: it is written under ``.tct/tmp`` and renamed.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from telcontar.core.identity import (
    IdentitySheet,
    marker_state,
    merge_readme,
    read_back,
    read_readme,
    write_readme,
)
from telcontar.core.plans.fsops import move_no_clobber
from telcontar.core.repository.base import KnowledgeBase
from telcontar.core.repository.ignore import README_NAME, readme_path

POINTER = "readme"
ReadmeState = Literal["none", "current", "edited", "no_markers", "damaged", "missing", "unreadable"]
_LINES = "`<!-- tct:begin -->` then `<!-- tct:end -->`, each on its own line"
README_NOTES = {
    "no_markers": "README.md has no tct markers, so tct leaves it alone. To let tct write the base "
    f"identity in it, the user adds these two lines to README.md: {_LINES}. Or ignore this.",
    "damaged": "README.md has damaged tct markers, so tct leaves it alone. The user fixes them: "
    f"{_LINES}, once each.",
    "missing": "README.md was removed: tct does not make it again. To start again, the user creates "
    f"README.md with the two lines {_LINES}.",
    "unreadable": "README.md cannot be read (not UTF-8, a link, or locked): tct does not touch it.",
}
"""Why a README is left alone and what the user can do (``tct status``, ``kb_status``,
``discovery_save``). Only the user edits README.md: an edit inside the block is read back as their
confirmation."""
Outcome = Literal[
    "none",
    "created",
    "updated",
    "unchanged",
    "no_markers",
    "damaged",
    "missing",
    "unreadable",
    "edited",
    "busy",
]


def _versions(kb: KnowledgeBase) -> dict[int, dict[str, Any]]:
    return {
        int(record_id[1:]): data
        for record_id, data in kb.records.live("sheet")
        if record_id.startswith("v") and record_id[1:].isdigit()
    }


def _sheet_of(data: dict[str, Any]) -> IdentitySheet:
    return IdentitySheet.model_validate({"sections": data["sections"]})


def current_sheet(kb: KnowledgeBase) -> tuple[int, IdentitySheet] | None:
    versions = _versions(kb)
    if not versions:
        return None
    latest = max(versions)
    return latest, _sheet_of(versions[latest])


def sheet_at(kb: KnowledgeBase, version: int) -> IdentitySheet | None:
    data = _versions(kb).get(version)
    return _sheet_of(data) if data else None


def save_sheet(
    kb: KnowledgeBase,
    sheet: IdentitySheet,
    *,
    actor: str,
    now: str,
    via: str,
    session_id: str | None,
) -> int:
    """Store ``sheet`` as the next version unless it equals the current one. Returns the version."""
    found = current_sheet(kb)
    if found is not None and found[1] == sheet:
        return found[0]
    version = (found[0] if found else 0) + 1
    kb.records.upsert(
        "sheet",
        f"v{version}",
        {
            "version": version,
            "sections": [s.model_dump(mode="json") for s in sheet.sections],
            "session_id": session_id,
            "at": now,
        },
    )
    kb.records.flush()
    kb.history.append(
        "sheet.updated",
        actor=actor,
        summary=f"identity sheet v{version}",
        data={"version": version, "via": via, "sections": [s.name for s in sheet.sections]},
    )
    return version


@dataclass
class Inspection:
    state: ReadmeState
    path: Path | None
    text: str | None
    rendered: IdentitySheet | None  # the version the file shows (by the pointer)
    edited: IdentitySheet | None  # that version with the user's edits applied


def inspect(kb: KnowledgeBase) -> Inspection:
    """What the README is, without changing anything."""
    pointer = kb.records.get("sheet", POINTER)
    path = readme_path(kb.root)
    if path is None:
        gone = pointer is not None and pointer.get("created")
        return Inspection("missing" if gone else "none", None, None, None, None)
    if path.is_symlink():
        return Inspection("unreadable", path, None, None, None)
    text = read_readme(path)
    if text is None:
        return Inspection("unreadable", path, None, None, None)
    markers = marker_state(text)
    if markers != "clean":
        return Inspection("no_markers" if markers == "none" else "damaged", path, text, None, None)
    rendered = sheet_at(kb, int(pointer["rendered_version"])) if pointer else None
    if rendered is None:
        return Inspection("current", path, text, None, None)
    edited = read_back(text, rendered)
    if edited is None:
        return Inspection("damaged", path, text, rendered, None)
    return Inspection("edited" if edited != rendered else "current", path, text, rendered, edited)


def readme_state(kb: KnowledgeBase) -> ReadmeState:
    return inspect(kb).state


def with_edits(latest: IdentitySheet, found: Inspection) -> IdentitySheet:
    """``latest`` with the sections the user edited in the file (a person's edit wins)."""
    if found.edited is None or found.rendered is None:
        return latest
    was = {s.name: s for s in found.rendered.sections}
    now = {s.name: s for s in found.edited.sections}
    changed = {name: s for name, s in now.items() if s != was.get(name)}
    sections = [changed.pop(s.name, s) for s in latest.sections]
    return IdentitySheet(sections=[*sections, *changed.values()])


def render_readme(
    kb: KnowledgeBase, *, actor: str, now: str, session_id: str | None = None
) -> Outcome:
    """Bring the README block to the latest sheet. Caller holds the write lock. Never raises for a
    README problem: the outcome says what happened."""
    latest = current_sheet(kb)
    if latest is None:
        return "none"
    version, sheet = latest
    found = inspect(kb)
    if found.state in ("no_markers", "damaged", "unreadable", "missing"):
        return found.state
    if found.state == "edited":
        merged = with_edits(sheet, found)
        if merged != sheet:
            version = save_sheet(
                kb, merged, actor=actor, now=now, via="readme", session_id=session_id
            )
            sheet = merged
    creating = found.path is None
    new_text = merge_readme(None if creating else found.text, sheet)
    if new_text is None:
        return "damaged"
    target = found.path or kb.root / README_NAME
    outcome: Outcome = "unchanged"
    if new_text != found.text:
        tmp = kb.layout.tct / "tmp"
        try:
            if creating:
                tmp.mkdir(parents=True, exist_ok=True)
                staged = tmp / f"readme-new-{os.getpid()}.tmp"
                staged.write_bytes(new_text.encode("utf-8"))
                try:
                    move_no_clobber(staged, target)
                except FileExistsError:
                    return "no_markers"  # made meanwhile: never over it; the temp file stays in .tct/tmp
                outcome = "created"
            else:
                if read_readme(target) != found.text:
                    return "edited"  # the user saved while we worked: read it back next time
                write_readme(target, new_text, tmp)
                outcome = "updated"
        except PermissionError:
            return "busy"  # a preview pane or an editor holds the file
        except OSError:
            return "unreadable"
    pointer = kb.records.get("sheet", POINTER) or {}
    kb.records.upsert(
        "sheet",
        POINTER,
        {"rendered_version": version, "created": True, "at": now}
        if pointer.get("rendered_version") != version or not pointer.get("created")
        else pointer,
    )
    kb.records.flush()
    if outcome != "unchanged":
        kb.history.append(
            "readme.written",
            actor=actor,
            summary=f"README.md {outcome} (sheet v{version})",
            data={"outcome": outcome, "version": version},
        )
    return outcome
