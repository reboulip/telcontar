"""``kb.init``, ``kb.open`` and ``kb.close``: create, open and close a base."""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path

from pydantic import BaseModel, ConfigDict

import telcontar
from telcontar.core import machinepolicy
from telcontar.core.commands import NoParams, command
from telcontar.core.commands.job import RESUMABLE
from telcontar.core.context import CallContext
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.ids import is_ulid, new_ulid
from telcontar.core.jobs import TERMINAL_STATES, Job, JobState
from telcontar.core.profiles import builtin_ids, load_profile
from telcontar.core.repository.base import (
    KnowledgeBase,
    init_base,
    migration_required,
    open_base,
    resolve_base,
)
from telcontar.core.repository.kbtoml import DEFAULT_PROFILE, read_kb_toml, update_kb_toml
from telcontar.core.repository.jsonl import write_atomic
from telcontar.core.repository.layout import LEGACY_DIR, Layout
from telcontar.core.state.jobstore import RoutingJobStore, SqliteJobStore
from telcontar.core.userconfig import Language

logger = logging.getLogger(__name__)


class KbInitParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str
    name: str | None = None
    profile: str = DEFAULT_PROFILE
    portable: bool = False


class KbInitResult(BaseModel):
    kb_id: str
    root: str
    name: str
    profile: str
    schema_version: int
    created: bool


class KbOpenParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str


class KbOpenResult(BaseModel):
    kb_id: str
    root: str
    name: str
    profile: str
    schema_version: int
    read_only: bool
    read_only_reason: str | None = None
    lang: str | None = None
    """The base's language pin: its screens and texts use it instead of the user's language."""
    trash_days: int = 60
    """After how many days in the trash the app offers to delete the files; 0: never."""


class KbCloseResult(BaseModel):
    kb_id: str
    closed: bool


@command("kb.init", params=KbInitParams, result=KbInitResult, read_only=False, needs_kb=False)
def kb_init(ctx: CallContext, params: KbInitParams) -> KbInitResult:
    """Create a base in an existing folder (or report the base already there)."""
    known = builtin_ids()
    if params.profile not in known:  # a local profile is chosen later, in .tct/kb.toml
        raise TctError(
            ErrorCode.invalid_argument,
            f"unknown profile {params.profile!r}",
            f"Built-in profiles: {', '.join(known)}.",
        )
    machinepolicy.check_profile(params.profile)
    folder = Path(params.path)
    if (folder / LEGACY_DIR).is_dir() and not Layout(folder).kb_toml.is_file():
        raise migration_required(folder)  # 1.x state is there: migrate, do not start afresh
    outcome = init_base(
        ctx.home,
        folder,
        name=params.name,
        profile=params.profile,
        portable=params.portable,
        clock=ctx.engine.clock,
        new_id=new_ulid,
        version=telcontar.__version__,
        user_home=ctx.engine.user_home,
        actor=ctx.actor,
    )
    return KbInitResult(
        kb_id=outcome.kb_id,
        root=os.fspath(outcome.root),
        name=outcome.name,
        profile=outcome.profile,
        schema_version=outcome.schema,
        created=outcome.created,
    )


def _open_result(handle: KnowledgeBase) -> KbOpenResult:
    return KbOpenResult(
        kb_id=handle.kb_id,
        root=os.fspath(handle.root),
        name=handle.settings.name,
        profile=handle.settings.profile,
        schema_version=handle.settings.schema,
        read_only=handle.read_only,
        read_only_reason=handle.read_only_reason,
        lang=handle.settings.lang,
        trash_days=handle.settings.trash_days,
    )


class SetLangParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lang: Language | None
    """``None`` removes the pin: the base follows the user's language again."""


class LangSet(BaseModel):
    kb_id: str
    lang: str | None


@command("kb.set_lang", params=SetLangParams, result=LangSet, read_only=False)
def kb_set_lang(ctx: CallContext, params: SetLangParams) -> LangSet:
    """Pin the base's language (in ``kb.toml``, shared with the folder), or remove the pin."""
    ctx.require_user("pinning the base's language")
    kb = ctx.kb
    if not isinstance(kb, KnowledgeBase):
        raise TctError(ErrorCode.internal, "an open base has an unexpected type")
    if kb.read_only:
        raise TctError(ErrorCode.kb_read_only, f"the base at {kb.root} is open read-only")
    with ctx.write_lock():
        update_kb_toml(kb.layout.kb_toml, {"lang": params.lang})
        kb.settings = read_kb_toml(kb.layout.kb_toml)
    return LangSet(kb_id=kb.kb_id, lang=kb.settings.lang)


@command("kb.open", params=KbOpenParams, result=KbOpenResult, read_only=True, needs_kb=False)
def kb_open(ctx: CallContext, params: KbOpenParams) -> KbOpenResult:
    """Open the base at (or above) a path, or by its id, and keep it open in the engine."""
    root = resolve_base(ctx.home, params.path)
    with ctx.engine.open_lock:  # a second open of the same base finds the first one's handle
        for handle in ctx.engine.open_kbs():
            if isinstance(handle, KnowledgeBase) and _same_root(handle.root, root):
                return _open_result(handle)
        opened = open_base(
            ctx.home,
            root,
            clock=ctx.engine.clock,
            new_id=new_ulid,
            version=telcontar.__version__,
            actor=ctx.actor,
        )
        try:
            _check_profile(opened)
        except TctError:
            opened.close()
            raise
        ctx.engine.register_kb(opened)
        _attach_jobs(ctx, opened)
    return _open_result(opened)


def _check_profile(handle: KnowledgeBase) -> None:
    """Refuse a base whose profile (or the built-in one its local profile extends) is outside the
    machine policy's ``allow.profiles``, however the base was made or copied."""
    if machinepolicy.load().rules.get("allow.profiles") is None:
        return
    try:
        profile = load_profile(handle.settings.profile, root=handle.root)
    except TctError as exc:
        if exc.code == ErrorCode.profile_validation:
            return  # unusable anyway: every use of it reports the validation error
        raise
    machinepolicy.check_profile(profile.lineage[0])


def _attach_jobs(ctx: CallContext, handle: KnowledgeBase) -> None:
    """Give a writable base's jobs a durable home and mark the ones a crash left as interrupted.

    Only when the engine routes jobs per base (``RoutingJobStore``): with the default in-memory
    store there is nothing to attach. A read-only base is left alone: a job running there belongs
    to the process that holds the writer lock.
    """
    router = ctx.engine.job_store
    if not isinstance(router, RoutingJobStore) or handle.read_only:
        return
    router.attach(handle.kb_id, SqliteJobStore(handle.state))
    try:
        recovered = ctx.jobs.recover()
        if ctx.engine.auto_resume:
            _resume(ctx, handle, recovered)
    except BaseException:
        router.detach(handle.kb_id)
        ctx.engine.unregister_kb(handle.kb_id)
        handle.close()
        raise


@command("kb.close", params=NoParams, result=KbCloseResult, read_only=True, needs_kb=True)
def kb_close(ctx: CallContext, params: NoParams) -> KbCloseResult:
    """Close an open base. Refused while one of its jobs is still running."""
    handle = ctx.kb
    assert handle is not None
    with ctx.write_lock():
        for job in ctx.jobs.jobs(handle.kb_id):
            if JobState(job["state"]) not in TERMINAL_STATES:
                raise TctError(
                    ErrorCode.job_running,
                    f"job {job['job_id']} is still {job['state']} on this base",
                    "Wait for it, or cancel it, then close the base.",
                    {"job_id": job["job_id"]},
                )
        ctx.engine.unregister_kb(handle.kb_id)
        router = ctx.engine.job_store
        if isinstance(router, RoutingJobStore):
            router.detach(handle.kb_id)
        handle.close()
    return KbCloseResult(kb_id=handle.kb_id, closed=True)


def _same_root(left: Path, right: Path) -> bool:
    return os.path.normcase(os.path.realpath(left)) == os.path.normcase(os.path.realpath(right))


def _resume(ctx: CallContext, handle: KnowledgeBase, recovered: list[Job]) -> None:
    """Resume the jobs a stop left on this base; fail the ones whose kind cannot resume."""
    for job in recovered:
        if job.kb != handle.kb_id or job.state != JobState.interrupted:
            continue
        factory = RESUMABLE.get(job.kind)
        if factory is None:
            ctx.jobs.fail(
                job.job_id,
                ErrorCode.internal,
                f"the {job.kind} job was interrupted and cannot resume",
                "Start it again.",
            )
            continue
        try:
            ctx.jobs.register(job.kind, factory(ctx.engine))
            ctx.jobs.resume(job.job_id)
        except TctError:  # for instance a second job of the kind already runs: leave it
            logger.warning("could not resume job %s (%s)", job.job_id, job.kind, exc_info=True)


class KbListEntry(BaseModel):
    kb_id: str
    root: str | None
    name: str | None
    last_open: str | None
    exists: bool
    """The folder still holds the base (``.tct/kb.toml``)."""
    open: bool


class KbList(BaseModel):
    bases: list[KbListEntry]


@command("kb.list", params=NoParams, result=KbList, read_only=True, needs_kb=False)
def kb_list(ctx: CallContext, params: NoParams) -> KbList:
    """The bases this machine has opened, the most recently opened first."""
    opened = {handle.kb_id for handle in ctx.engine.open_kbs()}
    found = []
    try:
        folders = [p for p in ctx.home.kbs_dir.iterdir() if p.is_dir() and is_ulid(p.name)]
    except OSError:
        folders = []
    for folder in folders:
        try:
            info = json.loads((folder / "kb.json").read_text(encoding="utf-8"))
        except OSError, ValueError:
            info = {}
        if not isinstance(info, dict):
            info = {}
        if info.get("forgotten") is True:
            continue
        roots = [r for r in info.get("roots") or [] if isinstance(r, str)]
        root = roots[0] if roots else None
        name = None
        exists = bool(root) and Layout(Path(str(root))).kb_toml.is_file()
        if exists:
            try:
                name = read_kb_toml(Layout(Path(str(root))).kb_toml).name
            except TctError:
                pass  # a broken kb.toml: listed, without its name
        last = info.get("last_open")
        found.append(
            KbListEntry(
                kb_id=folder.name,
                root=root,
                name=name,
                last_open=last if isinstance(last, str) else None,
                exists=exists,
                open=folder.name in opened,
            )
        )
    found.sort(key=lambda entry: entry.last_open or "", reverse=True)
    return KbList(bases=found)


class KbForgetParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kb_id: str


class KbForgetResult(BaseModel):
    kb_id: str
    forgotten: bool


@command("kb.forget", params=KbForgetParams, result=KbForgetResult, read_only=False, needs_kb=False)
def kb_forget(ctx: CallContext, params: KbForgetParams) -> KbForgetResult:
    """Take a base off the list of bases. Nothing is deleted: the folder, its ``.tct`` and the
    local state stay, and opening the base again lists it again."""
    kb_id = params.kb_id.upper()
    if kb_id in {handle.kb_id for handle in ctx.engine.open_kbs()}:
        raise TctError(ErrorCode.invalid_argument, "this base is open", "Close it first.")
    info = ctx.home.kb_dir(kb_id) / "kb.json"
    try:
        found = json.loads(info.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise TctError(ErrorCode.kb_not_found, f"no base {kb_id} in the list") from exc
    if not isinstance(found, dict):
        raise TctError(ErrorCode.kb_not_found, f"no base {kb_id} in the list")
    found["forgotten"] = True
    write_atomic(info, (json.dumps(found, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    return KbForgetResult(kb_id=kb_id, forgotten=True)
