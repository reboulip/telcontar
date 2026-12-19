"""``settings.get`` and ``settings.save``: the user settings the app shows and changes.

``save`` takes only the language, the routing and the egress settings: the approval mode and the
model providers are never changed from here (the providers have their own ``runtime.*``
commands). The engine reads ``config.toml`` once, so a save reloads it.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict

from telcontar.core.commands import NoParams, command
from telcontar.core.context import CallContext
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.userconfig import (
    EgressMode,
    EgressSettings,
    Language,
    RoutingSettings,
    Where,
    load_user_config,
    update_user_config,
)


class Settings(BaseModel):
    language: Language | None
    """``None``: never chosen (the app asks at its first run)."""
    routing: RoutingSettings
    egress: EgressSettings
    approval_mode: str
    """Shown, never changed from the app."""


@command("settings.get", params=NoParams, result=Settings, read_only=True, needs_kb=False)
def settings_get(ctx: CallContext, params: NoParams) -> Settings:
    """The user settings the app shows: language, routing, egress and the approval mode."""
    config = ctx.config
    return Settings(
        language=config.language,
        routing=config.routing,
        egress=config.egress,
        approval_mode=config.approval.mode,
    )


class EgressChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: EgressMode | None = None
    local_runtimes: list[str] | None = None


class SettingsSaveParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    language: Language | None = None
    routing: dict[str, Where] | None = None
    """Task name to ``local`` or ``runtime``; only the tasks of ``[routing]``."""
    egress: EgressChange | None = None


@command(
    "settings.save", params=SettingsSaveParams, result=Settings, read_only=False, needs_kb=False
)
def settings_save(ctx: CallContext, params: SettingsSaveParams) -> Settings:
    """Change the language, routing or egress settings (for the user only)."""
    ctx.require_user("changing the settings")
    changes: dict[str, Any] = {}
    if "language" in params.model_fields_set:
        changes["language"] = params.language  # None clears it
    if params.routing:
        unknown = set(params.routing) - set(RoutingSettings.model_fields)
        if unknown:
            raise TctError(
                ErrorCode.invalid_argument,
                f"unknown routing task(s): {', '.join(sorted(unknown))}",
                f"Tasks: {', '.join(RoutingSettings.model_fields)}.",
            )
        changes["routing"] = params.routing
    if params.egress is not None:
        changes["egress"] = params.egress.model_dump(exclude_none=True)
    if changes:
        update_user_config(ctx.home, changes)
        ctx.engine.config = load_user_config(ctx.home)
    return settings_get(ctx, NoParams())
