"""``setup.*``: the setup wizard of the app (AL5b), the same steps as ``tct setup`` (AL5a).

``setup.facts`` gives what the questions need, ``setup.plan`` lists every change the answers
would make (a read: nothing changes), and ``setup.apply`` makes them, for the user only and only
for the plan the user saw: its digest must match the plan computed again. The changes run as a
job (downloads and a first scan take time) and are recorded for ``tct uninstall setup``.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import threading
from collections.abc import AsyncIterator
from dataclasses import asdict
from typing import Any

from pydantic import BaseModel, ConfigDict, SecretStr

from telcontar.core import winregistry
from telcontar.core.client import ClientBase
from telcontar.core.commands import command
from telcontar.core.commands.runtime import CheckResult
from telcontar.core.context import CallContext
from telcontar.core.engine import Engine
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.ids import new_ulid
from telcontar.core.jobs import JobContext, JobHandler
from telcontar.core.profiles import builtin_ids
from telcontar.core.repository.kbtoml import DEFAULT_PROFILE
from telcontar.core.userconfig import ProviderSettings, UserConfig, load_user_config
from telcontar.install import explorer
from telcontar.install.manage import installed, read_manifest, tct_program
from telcontar.install.runtimes import RUNTIMES, InstallEnv
from telcontar.install.setup import (
    STEPS,
    Answers,
    ProviderAnswer,
    Setup,
    Step,
    model_facts,
    provider_1x,
    run,
)

SETUP = "setup"

_KEYS: dict[str, str] = {}
"""A key on its way to the setup job: never in the job's stored parameters."""
_KEYS_LOCK = threading.Lock()


class NoParams(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RuntimeRow(BaseModel):
    id: str
    label: str
    detected: bool
    connected: bool


class SetupFacts(BaseModel):
    language: str | None
    runtimes: list[RuntimeRow]
    explorer: bool | None
    """Is the right-click menu installed? ``None`` off Windows: there is nothing to offer."""
    provider: str | None
    """The provider the embedded runtime uses now, if any."""
    provider_1x: ProviderAnswer | None
    """The model telcontar 1.x used, to start from when 2.x has none."""
    model_lines: list[str]
    """The machine, then each local model: size, speed, quality, licence, origin."""
    fits: dict[str, bool]
    """Which local models this machine runs well: the default of each choice."""
    profiles: list[str]
    default_profile: str


class PlanParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    answers: Answers
    key: SecretStr | None = None
    """The provider's key, if the user typed one: never shown, never stored in a job."""


class StepView(BaseModel):
    name: str
    changes: list[str]
    notes: list[str]


class SetupPlan(BaseModel):
    steps: list[StepView]
    digest: str
    """What ``setup.apply`` needs: the changes the user saw."""


class ApplyParams(PlanParams):
    digest: str


class SetupStarted(BaseModel):
    job_id: str


def _env() -> InstallEnv:
    return InstallEnv.from_os()


def _wizard(ctx: CallContext, params: PlanParams) -> Setup:
    key = params.key.get_secret_value().strip() if params.key else ""
    return Setup(params.answers, ctx.home, _env(), tct_program(), key or None)


def _digest(steps: list[Step]) -> str:
    changes = [[step.name, step.changes] for step in steps]  # notes hold facts that drift
    return hashlib.sha256(json.dumps(changes).encode("utf-8")).hexdigest()


def _view(steps: list[Step]) -> list[StepView]:
    return [StepView(**asdict(step)) for step in steps]


@command("setup.facts", params=NoParams, result=SetupFacts, read_only=True, needs_kb=False)
def setup_facts(ctx: CallContext, params: NoParams) -> SetupFacts:
    """What the wizard's questions need: runtimes found on this machine, local models, profiles."""
    env, done = _env(), installed(ctx.home)
    config = load_user_config(ctx.home)
    lines, fits = model_facts(ctx.home)
    return SetupFacts(
        language=config.language,
        runtimes=[
            RuntimeRow(id=rid, label=r.label, detected=r.detected(env), connected=rid in done)
            for rid, r in RUNTIMES.items()
        ],
        explorer=None
        if winregistry.make_registry() is None
        else explorer.TARGET in read_manifest(ctx.home),
        provider=config.runtime.provider,
        provider_1x=provider_1x(ctx.home),
        model_lines=lines,
        fits=fits,
        profiles=sorted(builtin_ids()),
        default_profile=DEFAULT_PROFILE,
    )


@command("setup.plan", params=PlanParams, result=SetupPlan, read_only=True, needs_kb=False)
def setup_plan(ctx: CallContext, params: PlanParams) -> SetupPlan:
    """Every change the answers would make on this machine. Nothing changes."""
    steps = asyncio.run(run(_wizard(ctx, params), apply=False))
    return SetupPlan(steps=_view(steps), digest=_digest(steps))


class CheckParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: ProviderAnswer
    key: SecretStr | None = None
    """The key typed in the page; none uses the one stored for this provider."""


@command("setup.check", params=CheckParams, result=CheckResult, read_only=True, needs_kb=False)
def setup_check(ctx: CallContext, params: CheckParams) -> CheckResult:
    """Send one short request to a provider the user has typed and not saved yet: is it usable?
    Nothing is stored. ``model_unavailable`` with ``data.reason`` as for ``runtime.check``."""
    ctx.require_user("checking a model provider")
    from telcontar.agent import model, providers

    typed = params.provider
    providers.check_id(typed.id)
    entry = ProviderSettings(**typed.model_dump(exclude={"id", "key_env"}))
    provider = providers.resolve(UserConfig(providers={typed.id: entry}), typed.id)
    key = params.key.get_secret_value().strip() if params.key else ""
    built = model.build_model(
        provider, key or providers.api_key(typed.id), ctx.config.runtime.reasoning_effort
    )
    effort = asyncio.run(model.check(built, typed.id))
    return CheckResult(provider=typed.id, model=provider.model, reasoning_effort=effort)


class _AsUser(ClientBase):
    """The engine, called from the job's own event loop as the user who started the job."""

    def __init__(self, engine: Engine, actor: str) -> None:
        self.engine, self.actor = engine, actor

    async def call(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        return await self.engine.on_loop(self.engine.call(method, params, actor=self.actor))

    def subscribe(self) -> AsyncIterator[dict[str, Any]]:
        raise TctError(ErrorCode.not_supported, "the setup job follows its jobs by polling")

    async def aclose(self) -> None:
        return None

    async def __aenter__(self) -> _AsUser:
        return self


def setup_handler(engine: Engine) -> JobHandler:
    def handler(job: JobContext) -> dict[str, Any]:
        with _KEYS_LOCK:
            key = _KEYS.pop(str(job.params.get("key_ref")), None)
        answers = Answers.model_validate(job.params["answers"])
        wizard = Setup(answers, engine.home, _env(), str(job.params["command"]), key)
        client = _AsUser(engine, str(job.params["actor"]))
        steps = asyncio.run(
            run(wizard, apply=True, client=client, at=lambda n: job.progress(n, len(STEPS)))
        )
        engine.config = load_user_config(engine.home)
        return {"steps": [step.model_dump() for step in _view(steps)], "kb_id": wizard.kb_id}

    return handler


@command(
    "setup.apply",
    params=ApplyParams,
    result=SetupStarted,
    read_only=False,
    needs_kb=False,
    task_capable=True,
)
def setup_apply(ctx: CallContext, params: ApplyParams) -> SetupStarted:
    """Make the changes of the plan the user saw (for the user only). Returns a job: its result
    lists the changes made and the final check. ``base`` is any folder the user names."""
    ctx.require_user("setting telcontar up")
    wizard = _wizard(ctx, params)
    if _digest(asyncio.run(run(wizard, apply=False))) != params.digest:
        raise TctError(
            ErrorCode.invalid_argument,
            "the changes differ from the plan you saw",
            "Look at the plan again, then apply it.",
            {"reason": "stale_digest"},
        )
    ref = None
    if wizard.key is not None:
        ref = new_ulid()
        with _KEYS_LOCK:
            _KEYS[ref] = wizard.key
    ctx.jobs.register(SETUP, setup_handler(ctx.engine), exclusive=True)
    wire = {
        "answers": params.answers.model_dump(mode="json"),
        "command": wizard.command,
        "actor": ctx.actor,
        "key_ref": ref,
    }
    try:
        job = ctx.jobs.start(SETUP, params=wire)
    except BaseException:
        if ref is not None:
            with _KEYS_LOCK:
                _KEYS.pop(ref, None)
        raise
    return SetupStarted(job_id=job.job_id)
