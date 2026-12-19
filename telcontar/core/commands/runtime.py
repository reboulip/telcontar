"""``runtime.providers``, ``runtime.provider_set``, ``runtime.key_set``, ``runtime.check``: the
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

from telcontar.core.commands import NoParams, command
from telcontar.core.context import CallContext
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.userconfig import ProviderApi, load_user_config, update_user_config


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
    entry: dict[str, Any] = params.model_dump(exclude={"id", "use"})
    changes: dict[str, Any] = {"providers": {params.id: entry}}
    if params.use:
        changes["runtime"] = {"provider": params.id}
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
