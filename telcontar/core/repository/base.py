"""A knowledge base on disk: ``init_base`` creates one, ``open_base`` opens it for the engine.

``init_base`` writes only inside ``<root>/.tct/`` (a ``kb.toml``): no ``.tctignore``, no
``README.md``, so the clutter of a raw directory stays visible to the health check. It is
idempotent: an existing base is reported, never rewritten. It refuses a drive or filesystem root,
the user's home directory (when the caller says which it is) and the telcontar data directory.

``open_base`` finds the base (a path is resolved upwards to the nearest ``.tct/kb.toml``, like
git; a base id is looked up in the local state), then opens it **read-only** when any of these
holds, and says why: the ``kb.toml`` has a newer ``schema``; a record file has lines of a newer
format; another process holds the writer lock (``kbs/<kb_id>/writer.lock`` in the local state,
not in the shared folder). A writable open merges sync-conflict copies and repairs torn files.
It records the root and the open time in ``kbs/<kb_id>/kb.json``.

The history of the base (``base.history``, ``.tct/journal/``) is built here: ``init_base`` records
an ``init`` event when it creates a base, and a writable ``open_base`` that repaired or merged
something records one ``repair`` event. A read-only open writes nothing.

The local index (``base.state``, ``kbs/<kb_id>/state.db``, see ``telcontar.core.state``) is opened
after the repair and catches up with the records, also on a read-only open. A ``state.db`` with a
newer schema, or a Python without FTS5, makes the whole open fail with ``not_supported``.

``portable`` bases (local state inside ``.tct/local/``) are not available yet.
"""

from __future__ import annotations

import json
import logging
import os
import sys
from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from telcontar.core.clock import Clock, now_iso
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.graph.store import GraphStore
from telcontar.core.home import TctHome
from telcontar.core.ids import is_ulid, new_ulid
from telcontar.core.locks import FileLock
from telcontar.core.repository.history import KIND_INIT, KIND_REPAIR, History, HistoryMerge
from telcontar.core.repository.ignore import IgnoreMatcher
from telcontar.core.repository.jsonl import write_atomic
from telcontar.core.repository.kbtoml import (
    DEFAULT_PROFILE,
    SCHEMA_VERSION,
    KbSettings,
    create_kb_toml,
    read_kb_toml,
)
from telcontar.core.repository.layout import KB_TOML, LEGACY_DIR, TCT_DIR, Layout
from telcontar.core.repository.store import RecordStore, RepairReport
from telcontar.core.source import FileSystemSource
from telcontar.core.state.db import StateDB
from telcontar.core.userconfig import load_user_config

logger = logging.getLogger(__name__)

FILE_ATTRIBUTE_HIDDEN = 0x2
STATE_DB = "state.db"


@dataclass(frozen=True)
class InitResult:
    kb_id: str
    root: Path
    name: str
    profile: str
    schema: int
    created: bool


class KnowledgeBase:
    """An open base. It satisfies ``telcontar.core.context.KbHandle``."""

    def __init__(
        self,
        *,
        root: Path,
        settings: KbSettings,
        layout: Layout,
        records: RecordStore,
        history: History,
        state: StateDB,
        graph: GraphStore,
        read_only_reason: str | None,
        local_dir: Path,
        home: TctHome,
        lock: FileLock | None,
        repair_report: RepairReport,
        clock: Clock,
        new_id: Callable[[], str],
        version: str,
    ) -> None:
        self._root = root
        self.settings = settings
        self.layout = layout
        self.records = records
        self.history = history
        self.state = state
        self._graph = graph
        self.read_only_reason = read_only_reason
        self.local_dir = local_dir
        self.home = home
        self.repair_report = repair_report
        self.clock = clock
        self.new_id = new_id
        self.version = version
        self._lock = lock
        self._closed = False

    @property
    def kb_id(self) -> str:
        return self.settings.kb_id

    @property
    def root(self) -> Path:
        return self._root

    @property
    def read_only(self) -> bool:
        return self.read_only_reason is not None

    @property
    def graph(self) -> GraphStore:
        """The knowledge graph. Only the process that holds the writer lock may open it."""
        if self.read_only:
            raise TctError(
                ErrorCode.kb_read_only,
                f"the base at {self._root} is open read-only, so its graph is not available",
                self.read_only_reason or "",
            )
        return self._graph

    def source(self) -> FileSystemSource:
        """The files of the base, through the ``Source`` interface."""
        return FileSystemSource(self._root)

    def ignore(self) -> IgnoreMatcher:
        """A fresh ``.tctignore`` matcher (the file may have changed since the last scan)."""
        return IgnoreMatcher.load(self._root, data_dir=self.home.root)

    def close(self) -> None:
        """Flush the records, close the state database and release the writer lock. Safe to call
        twice."""
        if self._closed:
            return
        self._closed = True
        try:
            self.records.close()
        finally:
            try:
                self._graph.close()
            finally:
                try:
                    self.state.close()
                finally:
                    if self._lock is not None:
                        self._lock.release()


def _graph_engine(home: TctHome) -> str:
    """The engine named by ``[graph] engine``, read when the graph first opens."""
    return load_user_config(home).graph.engine


# -- finding a base --------------------------------------------------------------------------------


def find_base_root(start: Path) -> Path | None:
    """The nearest folder, at or above ``start``, that holds ``.tct/kb.toml``."""
    here = Path(os.path.abspath(start))
    if here.is_file():
        here = here.parent
    for folder in (here, *here.parents):
        if (folder / TCT_DIR / KB_TOML).is_file():
            return folder
    return None


def find_legacy_root(start: Path) -> Path | None:
    """The nearest folder, at or above ``start``, that holds a 1.x ``.organizer/`` folder."""
    here = Path(os.path.abspath(start))
    if here.is_file():
        here = here.parent
    for folder in (here, *here.parents):
        if (folder / LEGACY_DIR).is_dir():
            return folder
    return None


def migration_required(root: Path) -> TctError:
    """The error for a folder that 1.x organised and 2.x has not migrated yet."""
    return TctError(
        ErrorCode.migration_required,
        f"{root} holds a 1.x .organizer folder and no 2.x base",
        f"Run `tct migrate {root}` (add --dry-run to preview).",
        data={"path": os.fspath(root)},
    )


def resolve_base(home: TctHome, ref: str) -> Path:
    """The root of the base named by ``ref``: a path, or a base id known to the local state."""
    if is_ulid(ref.upper()):
        info = home.kb_dir(ref.upper()) / "kb.json"
        try:
            roots = json.loads(info.read_text(encoding="utf-8")).get("roots", [])
        except OSError, ValueError, AttributeError:
            roots = []
        for candidate in roots:
            if (Path(candidate) / TCT_DIR / KB_TOML).is_file():
                return Path(candidate)
        raise TctError(
            ErrorCode.kb_not_found,
            f"no base {ref.upper()} is known on this machine",
            "Open it by its folder path once.",
        )
    root = find_base_root(Path(ref))
    if root is None:
        legacy = find_legacy_root(Path(ref))
        if legacy is not None:
            raise migration_required(legacy)
        raise TctError(
            ErrorCode.kb_not_found,
            f"there is no base at or above {ref!r}",
            "Create one with kb.init.",
        )
    return root


# -- init -----------------------------------------------------------------------------------------


def _inside(path: Path, parent: Path) -> bool:
    try:
        key, base = os.path.normcase(os.fspath(path)), os.path.normcase(os.fspath(parent))
        return os.path.commonpath([key, base]) == base
    except ValueError:
        return False


def _same(left: Path, right: Path) -> bool:
    return os.path.normcase(os.fspath(left)) == os.path.normcase(os.fspath(right))


def _refuse_dangerous_root(root: Path, home: TctHome, user_home: Path | None) -> None:
    real = Path(os.path.realpath(root))
    reason = None
    if real.parent == real:
        reason = "a drive or filesystem root"
    elif user_home is not None and _same(real, Path(os.path.realpath(user_home))):
        reason = "the home directory itself"
    elif _inside(real, Path(os.path.realpath(home.root))):
        reason = "telcontar's own data folder"
    if reason is not None:
        raise TctError(
            ErrorCode.invalid_argument,
            f"refusing to create a base in {reason}: {root}",
            "Pick a folder that holds the documents you want to organise.",
        )


def _hide_on_windows(path: Path, *, platform: str = sys.platform, kernel32: Any = None) -> None:
    """Set the hidden attribute on ``.tct`` (as git does for ``.git``). Best effort."""
    if platform != "win32":
        return
    try:
        if kernel32 is None:
            import ctypes

            kernel32 = getattr(ctypes, "windll").kernel32
        attributes = kernel32.GetFileAttributesW(str(path))
        if attributes != 0xFFFFFFFF and attributes != -1:
            kernel32.SetFileAttributesW(str(path), attributes | FILE_ATTRIBUTE_HIDDEN)
    except Exception:
        logger.debug("could not hide %s", path, exc_info=True)


def can_allow_folders() -> bool:
    """Whether ``tct allow-folders`` can work here (see ``install/folders.py``)."""
    return sys.platform == "win32" and bool(getattr(sys, "frozen", False))


def _refused(root: Path) -> TctError:
    hint = "Check that you may create files there, or pick another folder."
    if sys.platform == "win32":
        hint = (
            "Windows may protect this folder against ransomware (Controlled folder access). "
            + ("Run `tct allow-folders`, then try again. " if can_allow_folders() else "")
            + "Or pick a folder outside Documents, Desktop and Pictures."
        )
    return TctError(
        ErrorCode.write_refused,
        f"the system refuses that telcontar writes in {root}",
        hint,
        {"path": os.fspath(root), "can_allow": can_allow_folders()},
    )


@contextmanager
def creating_in(root: Path) -> Generator[None]:
    """Name the cause when the system refuses the first write in an existing folder.

    Defender's controlled folder access protects Documents, Desktop and Pictures, OneDrive included.
    It answers "file not found" (WinError 2), not "access denied", to a program it does not know.
    """
    try:
        yield
    except (FileNotFoundError, PermissionError) as exc:
        logger.warning("cannot write in the folder of a base", exc_info=True)
        raise _refused(root) from exc


def _writable(folder: Path) -> bool:
    if sys.platform != "win32":
        return os.access(folder, os.W_OK)
    # `os.access` ignores the protection: only a real file tells. Windows removes it when it closes.
    flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_TEMPORARY
    try:
        os.close(os.open(folder / f".tct-probe-{new_ulid()}", flags))
    except OSError:
        return False
    return True


def refusal(root: Path, exc: BaseException) -> TctError | None:
    """``write_refused`` when ``exc`` comes from a folder of the open base at ``root`` that refuses
    writes, else ``None``: a file that vanished or that another program holds is not that. The folder
    is the one of the file that failed, or ``.tct`` when the error names none of this base."""
    if not isinstance(exc, FileNotFoundError | PermissionError):
        return None
    named = [Path(n).parent for n in (exc.filename, exc.filename2) if isinstance(n, str)]
    inside = [folder for folder in named if folder.is_relative_to(root)]
    refused = [f for f in inside or [root / TCT_DIR] if f.is_dir() and not _writable(f)]
    return _refused(root) if refused else None


def init_base(
    home: TctHome,
    root: Path,
    *,
    name: str | None = None,
    profile: str = DEFAULT_PROFILE,
    portable: bool = False,
    clock: Clock,
    new_id: Callable[[], str],
    version: str,
    user_home: Path | None = None,
    actor: str = "system",
) -> InitResult:
    """Create ``.tct/kb.toml`` in an existing folder, or report the base that is already there.

    ``actor`` says who asked; the ``init`` event in the history of the new base records it.
    """
    if portable:
        raise TctError(
            ErrorCode.not_supported,
            "portable bases are not available yet",
            "Leave `portable` off: the local state goes in telcontar's data folder.",
        )
    root = Path(os.path.abspath(root))
    if not root.is_dir():
        raise TctError(
            ErrorCode.invalid_argument, f"{root} is not an existing folder", "Create it first."
        )
    _refuse_dangerous_root(root, home, user_home)
    layout = Layout(root)
    if layout.kb_toml.is_file():
        existing = read_kb_toml(layout.kb_toml)
        return InitResult(
            existing.kb_id, root, existing.name, existing.profile, existing.schema, created=False
        )
    settings = KbSettings(
        kb_id=new_id(),
        name=name or root.name,
        created=now_iso(clock),
        profile=profile,
        created_by=version,
    )
    with creating_in(root):
        layout.tct.mkdir(exist_ok=True)
        create_kb_toml(layout, settings)
        _hide_on_windows(layout.tct)
        History(layout, clock=clock, new_id=new_id, by=f"tct/{version}", read_only=False).append(
            KIND_INIT,
            actor=actor,
            summary=f"Base created: {settings.name}",
            data={
                "kb_id": settings.kb_id,
                "name": settings.name,
                "profile": settings.profile,
                "schema": settings.schema,
            },
        )
    return InitResult(settings.kb_id, root, settings.name, settings.profile, settings.schema, True)


# -- open -----------------------------------------------------------------------------------------


def open_base(
    home: TctHome,
    ref: str | Path,
    *,
    clock: Clock,
    new_id: Callable[[], str],
    version: str,
    actor: str = "system",
) -> KnowledgeBase:
    """Open the base named by a path or a base id. See the module docstring for read-only cases."""
    from telcontar.core.repository.store import inspect

    root = resolve_base(home, os.fspath(ref))
    layout = Layout(root)
    settings = read_kb_toml(layout.kb_toml)
    local_dir = home.kb_dir(settings.kb_id)
    local_dir.mkdir(parents=True, exist_ok=True)

    reason: str | None = None
    lock: FileLock | None = FileLock(local_dir / "writer.lock")
    if settings.schema > SCHEMA_VERSION:
        reason = (
            f"kb.toml uses schema {settings.schema}; this telcontar understands {SCHEMA_VERSION}"
        )
    elif lock is not None and not lock.try_acquire():
        reason = "another telcontar process is writing to this base"
    if reason is None and inspect(layout).newer:
        reason = "record files use a newer format than this telcontar understands"
    if reason is not None and lock is not None:
        lock.release()
        lock = None

    store = RecordStore(
        layout, clock=clock, writer=f"tct/{version}", read_only=reason is not None, new_id=new_id
    )
    history = History(
        layout, clock=clock, new_id=new_id, by=f"tct/{version}", read_only=reason is not None
    )
    try:
        report = store.repair()
        if reason is None:
            copies = history.merge_conflict_copies()
            if not report.is_empty() or copies.merged:
                history.append(
                    KIND_REPAIR,
                    actor=actor,
                    summary=_repair_summary(report, copies),
                    data={
                        **report.to_dict(),
                        "history_merged": list(copies.merged),
                        "history_unmerged": list(copies.unmerged),
                    },
                )
        # The local index catches up with the repaired records (also on a read-only open: it is
        # local state). A newer schema or a Python without FTS5 refuses the whole base.
        state = StateDB.open(
            local_dir / STATE_DB,
            layout=layout,
            records=store,
            clock=clock,
            ignore=lambda: IgnoreMatcher.load(root, data_dir=home.root),
        )
    except BaseException:
        store.close()
        if lock is not None:
            lock.release()
        raise
    _remember(local_dir, settings.kb_id, root, now_iso(clock))
    return KnowledgeBase(
        root=root,
        settings=settings,
        layout=layout,
        records=store,
        history=history,
        state=state,
        graph=GraphStore(store, layout, local_dir / "graph", lambda: _graph_engine(home)),
        read_only_reason=reason,
        local_dir=local_dir,
        home=home,
        lock=lock,
        repair_report=report,
        clock=clock,
        new_id=new_id,
        version=version,
    )


def _repair_summary(report: RepairReport, copies: HistoryMerge) -> str:
    damaged = len(set(report.truncated) | set(report.corrupt))
    merged = len(report.merged) + len(copies.merged)
    parts = []
    if damaged:
        parts.append(f"{damaged} damaged record file(s) repaired")
    if merged:
        parts.append(f"{merged} sync-conflict copy(ies) merged")
    return "; ".join(parts) or "base repaired on open"


def _remember(local_dir: Path, kb_id: str, root: Path, opened_at: str) -> None:
    """Write ``kbs/<kb_id>/kb.json``: the last known roots and the last open time."""
    info = local_dir / "kb.json"
    roots: list[str] = []
    try:
        previous = json.loads(info.read_text(encoding="utf-8")).get("roots", [])
        roots = [r for r in previous if isinstance(r, str)]
    except OSError, ValueError, AttributeError:
        pass
    key = os.path.normcase(os.path.realpath(root))
    roots = [str(root)] + [r for r in roots if os.path.normcase(os.path.realpath(r)) != key]
    payload = {"kb_id": kb_id, "roots": roots, "last_open": opened_at}
    try:
        write_atomic(
            info, (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        )
    except OSError:
        logger.warning("could not write %s of base %s", info.name, kb_id, exc_info=True)
