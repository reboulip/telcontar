"""``runtime.providers``, ``runtime.provider_set``, ``runtime.provider_remove``, ``runtime.key_set``, ``runtime.check``: the
embedded runtime's providers (AL3a).

For the user only (``tct`` and the app): the model never chooses where its own calls go, nor
with which key. These are the only commands that touch the providers, the model and the key.
A key goes straight to the OS keyring and never comes back. ``telcontar.agent`` is imported
inside each command: this module is imported at every engine start.
"""

from __future__ import annotations

import asyncio
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, SecretStr

from telcontar.core import budget, machinepolicy
from telcontar.core.commands import NoParams, command
from telcontar.core.context import CallContext
from telcontar.core.engine import Engine
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.jobs import JobContext, JobHandler, JobState
from telcontar.core.repository.base import KnowledgeBase
from telcontar.core.safety import egress
from telcontar.core.userconfig import (
    ProviderApi,
    UserConfig,
    load_user_config,
    update_user_config,
)


class ProviderRow(BaseModel):
    id: str
    base_url: str | None
    model: str | None
    api: ProviderApi
    api_version: str | None
    price_input_per_m: float | None
    price_output_per_m: float | None
    has_key: bool | None
    """``None``: the OS keyring cannot tell."""
    active: bool


class ProviderList(BaseModel):
    providers: list[ProviderRow]
    active: str | None


@command("runtime.providers", params=NoParams, result=ProviderList, read_only=True, needs_kb=False)
def runtime_providers(ctx: CallContext, params: NoParams) -> ProviderList:
    """The configured providers, with whether a key is stored. Never a key."""
    ctx.require_user("listing the model providers")
    from telcontar.agent import providers

    rows = [ProviderRow(**row) for row in providers.listing(ctx.config)]
    return ProviderList(providers=rows, active=ctx.config.runtime.provider)


class ProviderSetParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    base_url: str
    model: str | None = None
    api: ProviderApi = "chat_completions"
    api_version: str | None = None
    price_input_per_m: float | None = Field(default=None, ge=0)
    price_output_per_m: float | None = Field(default=None, ge=0)
    use: bool = False
    """Also make it the embedded runtime's provider."""


@command(
    "runtime.provider_set",
    params=ProviderSetParams,
    result=ProviderList,
    read_only=False,
    needs_kb=False,
)
def runtime_provider_set(ctx: CallContext, params: ProviderSetParams) -> ProviderList:
    """Add or replace a ``[providers.<id>]`` entry (an unset field is removed), and use it if asked."""
    ctx.require_user("changing the model providers")
    from telcontar.agent import providers

    providers.check_id(params.id)
    if problem := providers.url_problem(params.base_url):
        raise TctError(ErrorCode.invalid_argument, problem, "Use https, or http to localhost.")
    machinepolicy.check_provider(params.base_url, params.model)
    entry: dict[str, Any] = params.model_dump(exclude={"id", "use"})
    changes: dict[str, Any] = {"providers": {params.id: entry}}
    if params.use:
        changes["runtime"] = {"provider": params.id}
    update_user_config(ctx.engine.home, changes)
    ctx.engine.config = load_user_config(ctx.engine.home)
    return runtime_providers(ctx, NoParams())


class ProviderRemoveParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str


@command(
    "runtime.provider_remove",
    params=ProviderRemoveParams,
    result=ProviderList,
    read_only=False,
    needs_kb=False,
)
def runtime_provider_remove(ctx: CallContext, params: ProviderRemoveParams) -> ProviderList:
    """Remove a provider and its key. When it was in use, none is: another one would send the
    documents to an endpoint the user did not choose."""
    ctx.require_user("removing a model provider")
    from telcontar.agent import providers

    if params.id not in ctx.config.providers:
        raise TctError(
            ErrorCode.invalid_argument,
            f"there is no [providers.{params.id}] entry",
            "Use an id of the list.",
        )
    # The key first: a provider without a key can be removed again, a key without its provider is lost.
    providers.delete_key(params.id)
    changes: dict[str, Any] = {"providers": {params.id: None}}
    if ctx.config.runtime.provider == params.id:
        changes["runtime"] = {"provider": None}
    update_user_config(ctx.engine.home, changes)
    ctx.engine.config = load_user_config(ctx.engine.home)
    return runtime_providers(ctx, NoParams())


class KeySetParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: str
    key: SecretStr = Field(min_length=1)


class KeySet(BaseModel):
    provider: str
    stored: bool


@command("runtime.key_set", params=KeySetParams, result=KeySet, read_only=False, needs_kb=False)
def runtime_key_set(ctx: CallContext, params: KeySetParams) -> KeySet:
    """Store a provider's key in the OS keyring (``keyring_unavailable`` when there is none)."""
    ctx.require_user("storing a model key")
    from telcontar.agent import providers

    providers.set_key(params.provider, params.key.get_secret_value())
    return KeySet(provider=params.provider, stored=True)


class CheckParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: str | None = None
    """Default: the embedded runtime's provider."""


class CheckResult(BaseModel):
    provider: str
    model: str
    reasoning_effort: str | None
    """The effort the endpoint accepted; ``None`` when none is sent (or it refused one)."""


@command("runtime.check", params=CheckParams, result=CheckResult, read_only=True, needs_kb=False)
def runtime_check(ctx: CallContext, params: CheckParams) -> CheckResult:
    """Send one short request to the provider. ``model_unavailable`` with ``data.reason`` when
    it cannot be used: no_provider, unknown_provider, bad_base_url, bad_config, no_model, no_key,
    bad_key, unknown_model, unreachable or refused."""
    ctx.require_user("checking a model provider")
    from telcontar.agent import model, providers

    provider = providers.resolve(ctx.config, params.provider)
    built = model.build_model(
        provider, providers.api_key(provider.id), ctx.config.runtime.reasoning_effort
    )
    effort = asyncio.run(model.check(built, provider.id))
    return CheckResult(provider=provider.id, model=provider.model, reasoning_effort=effort)


# -- runtime.serve: a worklist served headless (AL3b) ----------------------------------------

SERVE = "runtime_serve"
BUSY_KINDS = ("analyze", "scan", "plan_apply", SERVE)


class ServeParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    worklist_id: str = Field(min_length=1, max_length=100)
    budget_tokens: int = Field(
        ge=1, description="The estimate the user agreed to: the run stops at twice it."
    )
    run_id: str | None = Field(default=None, description="The placement run a P worklist fills.")


class ServeStarted(BaseModel):
    job_id: str


class ServeReport(BaseModel):
    worklist_id: str
    batches: int
    items: int
    """Documents the model is done with, the failed ones included."""
    remaining: int
    failed: int = 0
    """Documents the model could not finish."""
    requests: int
    input_tokens: int
    output_tokens: int
    total_tokens: int
    limit_tokens: int
    stopped: str
    """``done``; ``limit``: the tokens allowed (the base's cap, twice the estimate) are spent;
    ``error``: the provider kept refusing, the run stopped with what it spent; ``rate_limit``: the
    same, for its rate limit; ``cancelled``: the
    user stopped it (the job itself ends as ``succeeded``, with this report)."""
    price_usd: float | None
    """At the price the user gave for this provider; ``None`` when none is set."""


def user_price(config: UserConfig) -> budget.Price | None:
    """The price the user gave for the runtime's provider, when both halves are set."""
    settings = config.providers.get(config.runtime.provider or "")
    if settings is None or None in (settings.price_input_per_m, settings.price_output_per_m):
        return None
    return budget.Price(
        input_per_m=settings.price_input_per_m or 0.0,
        output_per_m=settings.price_output_per_m or 0.0,
    )


def serve_handler(engine: Engine) -> JobHandler:
    def handler(job: JobContext) -> dict[str, Any]:
        from telcontar.agent import driver
        from telcontar.agent.runtime import model_for

        params = ServeParams.model_validate(job.params["serve"])
        limit = int(job.params["limit_tokens"])
        served = asyncio.run(
            driver.serve(
                engine,
                str(job.kb),
                params.worklist_id,
                model_for(engine.config),
                limit_tokens=limit,
                run_id=params.run_id,
                lang=str(job.params.get("lang") or engine.config.language or "en"),
                parallel=engine.config.runtime.parallel,
                between=job.raise_if_cancelled,
                progress=job.progress,
                on_wait=job.waiting,
            )
        )
        usage = served.usage
        price = user_price(engine.config)
        cost = None
        if price is not None:
            cost = round(budget.cost(price, usage.input_tokens, usage.output_tokens), 6)
        return ServeReport(
            worklist_id=served.worklist_id,
            batches=served.batches,
            items=served.items,
            remaining=served.remaining,
            failed=served.failed,
            requests=usage.requests,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            total_tokens=usage.total_tokens,
            limit_tokens=limit,
            stopped=served.stopped,
            price_usd=cost,
        ).model_dump(mode="json")

    return handler


@command(
    "runtime.serve", params=ServeParams, result=ServeStarted, read_only=False, task_capable=True
)
def runtime_serve(ctx: CallContext, params: ServeParams) -> ServeStarted:
    """Serve a worklist with the embedded runtime, as a job: one agent run per document, with the
    journey's skill and tools only. For the user only: the model never starts a paid run."""
    ctx.require_user("running the embedded runtime")
    from telcontar.agent import providers
    from telcontar.agent.driver import JOB_ACTOR

    kb = ctx.kb
    if not isinstance(kb, KnowledgeBase):
        raise TctError(ErrorCode.internal, "an open base has an unexpected type")
    if kb.read_only:
        raise TctError(ErrorCode.kb_read_only, f"the base at {kb.root} is open read-only")
    if egress._withheld(JOB_ACTOR, ctx.config, kb):
        raise TctError(
            ErrorCode.egress_blocked,
            "this base is local only: the embedded runtime may not read its documents",
            "Declare the runtime local (egress.local_runtimes) only if its model runs here.",
            {"reason": "local_only"},
        )
    providers.api_key(providers.resolve(ctx.config).id)  # fail now, not in the job
    for other in ctx.jobs.jobs(kb.kb_id):
        if other["state"] in (JobState.queued, JobState.running) and other["kind"] in BUSY_KINDS:
            raise TctError(
                ErrorCode.job_running,
                f"a {other['kind']} job is running (job {other['job_id']})",
                "Wait for it, or cancel it.",
                {"job_id": other["job_id"]},
            )
    cap = kb.settings.cap_tokens
    limit = min(2 * params.budget_tokens, cap) if cap > 0 else 2 * params.budget_tokens
    ctx.jobs.register(SERVE, serve_handler(ctx.engine))
    wire = {
        "serve": params.model_dump(mode="json"),
        "limit_tokens": limit,
        "lang": kb.settings.lang or ctx.config.language or "en",  # the base's pin wins
    }
    return ServeStarted(job_id=ctx.jobs.start(SERVE, kb=kb.kb_id, params=wire).job_id)
