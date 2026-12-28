"""``doc.by_hand``: the documents telcontar could not read well (L0 to L2), for the user to read and
describe, and ``doc.open``: the file in its own application (BL46). For the user only: a model never
opens a window on the user's computer. What they type is saved by ``doc.set_metadata``, as ``human``.
"""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from telcontar.core.analysis.worklist import MAX_OFFERS
from telcontar.core.commands import command
from telcontar.core.commands.doc_text import live_row
from telcontar.core.commands.placement import live_rows
from telcontar.core.commands.plan import _kb
from telcontar.core.context import CallContext
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.extraction.fragments import sidecar_path
from telcontar.core.profiles import load_profile
from telcontar.core.profiles.model import label_text
from telcontar.core.repository.base import KnowledgeBase
from telcontar.core.safety import confine
from telcontar.core.state.knowledge import doc_level
from telcontar.core.state.status import Level, level

MOST = 500
WEAK = "weak"

# What a double click runs instead of showing. Not a list of what may open: unusual formats are the
# reason for this screen.
PROGRAMS = frozenset(
    ".app .appimage .appinstaller .application .appref-ms .appx .appxbundle .bat .chm .cmd .com "
    ".command .cpl .desktop .diagcab .exe .fileloc .gadget .hta .inetloc .inf .jar .jnlp .js .jse "
    ".library-ms .lnk .msc .msi .msix .msixbundle .msp .mst .pif .pkg .ps1 .psm1 .py .pyc .pyw .pyz "
    ".pyzw .reg .run .scf .scpt .scr .sct .search-ms .settingcontent-ms .sh .terminal .tool .url .vb "
    ".vbe .vbs .webloc .website .workflow .ws .wsb .wsf .wsh .xll".split()
)


class ByHandParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lang: Literal["en", "fr", "de"] | None = None
    """The language of the labels."""


class ByHandItem(BaseModel):
    doc_id: str
    path: str
    level: Level
    reason: str
    """Why the file was not read (``encrypted``, ``no_text``...), or ``weak``: read, but not enough."""


class Named(BaseModel):
    id: str
    label: str | None
    """The label the profile gives, if any."""


class ByHandField(Named):
    required: bool


class ByHand(BaseModel):
    total: int
    unread: int
    items: list[ByHandItem]
    fields: list[ByHandField]
    types: list[Named]


def weak_documents(kb: KnowledgeBase) -> list[ByHandItem]:
    """The documents below L3, one for each content (copies share what the user types), those that
    could not be read first. The only rule: the screen and the health check both use it."""
    required = load_profile(kb.settings.profile, root=kb.root).required_fields()
    contents = {
        row["content_id"]: row
        for row in kb.state.query(
            "SELECT content_id, prequal_producer, failed_reason FROM contents"
        )
    }
    with_text = {
        r["content_id"] for r in kb.state.query("SELECT DISTINCT content_id FROM fragments")
    }
    no_result = {
        r["content_id"]
        for r in kb.state.query(
            "SELECT DISTINCT f.content_id FROM offer o JOIN fragments f ON f.text_hash = o.text_hash "
            "JOIN documents d ON d.doc_id = o.doc_id AND d.content_id = f.content_id "
            "WHERE o.depth IN ('L2', 'L3') AND o.count >= ?",
            (MAX_OFFERS,),
        )
    }
    found: dict[str, ByHandItem] = {}
    for row, merged in sorted(live_rows(kb), key=lambda pair: pair[0]["path"]):
        content_id = row["content_id"]
        if content_id in found:
            continue
        content = contents.get(content_id)
        reached = doc_level(
            level(
                doc_producer=row["prequal_producer"],
                content_producer=content["prequal_producer"] if content else None,
            ),
            required,
            merged,
        )
        if reached not in ("L0", "L1", "L2"):
            continue
        reason = content["failed_reason"] if content else None
        if not reason and content_id not in with_text and sidecar_path(kb, content_id).is_file():
            reason = "no_text"  # it was opened, and nothing was in it: a scan, an image
        if not reason and reached != "L2" and content_id in no_result:
            reason = "no_result"
        found[content_id] = ByHandItem(
            doc_id=row["doc_id"], path=row["path"], level=reached, reason=reason or WEAK
        )
    return sorted(found.values(), key=lambda item: item.reason == WEAK)


def unread(items: list[ByHandItem]) -> list[ByHandItem]:
    return [item for item in items if item.reason != WEAK]


@command("doc.by_hand", params=ByHandParams, result=ByHand, read_only=True)
def doc_by_hand(ctx: CallContext, params: ByHandParams) -> ByHand:
    """The documents to read by hand, and the fields the user can fill."""
    ctx.require_user("the list of documents to read by hand")
    kb = _kb(ctx)
    profile = load_profile(kb.settings.profile, root=kb.root)
    required = set(profile.required_fields())
    items = weak_documents(kb)

    def label(said: Any) -> str | None:
        return label_text(said, params.lang, "") or None

    return ByHand(
        total=len(items),
        unread=len(unread(items)),
        items=items[:MOST],
        fields=[
            ByHandField(id=name, label=label(field.label), required=name in required)
            for name, field in profile.doc.fields.items()
        ],
        types=[Named(id=t.id, label=label(t.label)) for t in profile.doc.document_types],
    )


class OpenParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    doc: str


class Opened(BaseModel):
    path: str


@command("doc.open", params=OpenParams, result=Opened, read_only=True)
def doc_open(ctx: CallContext, params: OpenParams) -> Opened:
    """Open the file in the application the user's system has for it. Never a program."""
    ctx.require_user("opening a file on the user's screen")
    kb = _kb(ctx)
    row = live_row(kb, params.doc)
    try:
        rel = kb.source().stat(row["path"]).rel  # the spelling that is on disk
    except FileNotFoundError:
        raise TctError(
            ErrorCode.invalid_argument,
            f"{row['path']} is missing from the folder",
            "Scan the base again, or ask for a document that is still there.",
        ) from None
    path = confine(kb.root, rel).abs
    if _is_program(path) or _is_program(path.resolve()):  # a link must not hide what it leads to
        raise TctError(
            ErrorCode.not_supported,
            f"{row['path']} is a program: telcontar does not open it",
            "Open it yourself if you know where it comes from.",
        )
    if not launch(path):
        raise TctError(
            ErrorCode.not_supported,
            "this computer could not open the file",
            "Open the file yourself.",
        )
    return Opened(path=row["path"])


def _is_program(path: Path) -> bool:
    _, dot, last = path.name.rstrip(" .").rpartition(".")  # Windows drops a final dot
    suffix = (dot + last).lower() if dot else ""  # also of a file named only ".bat"
    if suffix in PROGRAMS:
        return True
    if sys.platform == "win32":
        return suffix in os.environ.get("PATHEXT", "").lower().split(";") and bool(suffix)
    return not suffix and bool(path.stat().st_mode & stat.S_IXUSR)


def launch(path: Path) -> bool:
    """Hand the file to the system. False when it cannot open it. Tests replace it."""
    if sys.platform == "win32":
        try:
            os.startfile(path)
        except OSError:  # no application for it, access denied, or the user said no
            return False
        return True
    if sys.platform == "darwin":
        opener: str | None = "/usr/bin/open"
    elif os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"):
        opener = shutil.which("xdg-open")
    else:
        opener = None
    if opener is None:
        return False
    subprocess.Popen(  # noqa: S603  (no shell; the path is absolute, so never an option)
        [opener, str(path)],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    return True
