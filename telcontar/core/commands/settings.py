"""``settings.get`` and ``settings.save``: the user settings the app shows and changes.

``save`` takes the language, the approval mode, the routing, the egress and the update settings, from
the user only. The model providers have their own ``runtime.*`` commands. The engine reads ``config.toml`` once, so a save reloads it. A value the machine policy
would override is refused before anything is written (``policy_locked``).
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict

from telcontar import __version__
from telcontar.core import machinepolicy
from telcontar.core.commands import NoParams, command
from telcontar.core.context import CallContext
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.userconfig import (
    EgressMode,
    EgressSettings,
    Language,
    RoutingSettings,
    ApprovalMode,
    UserConfig,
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
    version: str
    check_updates: bool
    """``[updates] check``: the app looks for a newer release when it opens."""
    locked: list[str] = []
    """Dotted settings the machine policy imposes (ADR-41), e.g. ``egress.mode``: shown locked."""
    machine_policy: str | None = None
    """Where the machine policy comes from (``registry``, the file), or why its file was ignored."""


@command("settings.get", params=NoParams, result=Settings, read_only=True, needs_kb=False)
def settings_get(ctx: CallContext, params: NoParams) -> Settings:
    """The user settings the app shows: language, routing, egress and the approval mode (the
    effective values, after the machine policy), and which of them the machine policy locks."""
    config = ctx.config
    policy = machinepolicy.load()
    return Settings(
        language=config.language,
        routing=config.routing,
        egress=config.egress,
        approval_mode=config.approval.mode,
        version=__version__,
        check_updates=config.updates.check,
        locked=policy.locked(),
        machine_policy=policy.note,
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
    check_updates: bool | None = None
    approval_mode: ApprovalMode | None = None


@command(
    "settings.save", params=SettingsSaveParams, result=Settings, read_only=False, needs_kb=False
)
def settings_save(ctx: CallContext, params: SettingsSaveParams) -> Settings:
    """Change the language, approval, routing, egress or update settings (for the user only)."""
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
    if params.approval_mode is not None:
        changes["approval"] = {"mode": params.approval_mode}
    if params.check_updates is not None:
        changes["updates"] = {"check": params.check_updates}
    if changes:
        changes = _refuse_locked(ctx.config, changes)
        if changes:
            update_user_config(ctx.home, changes)
        ctx.engine.config = load_user_config(ctx.home)
    return settings_get(ctx, NoParams())


def _refuse_locked(config: UserConfig, changes: dict[str, Any]) -> dict[str, Any]:
    """Refuse the whole save (``policy_locked``) when an asked value would not become the
    effective one; the machine's own value or a stricter one is fine. Nothing is written yet.
    Returns the changes to write: a locked value the app sent back (it is the effective one) is
    left out, so the user's file never keeps a value the user did not choose."""
    asked = [
        (section, key, value)
        for section, values in changes.items()
        if isinstance(values, dict)  # the language is never locked
        for key, value in values.items()
    ]
    wanted = config.model_copy(deep=True)
    for section, key, value in asked:
        setattr(getattr(wanted, section), key, value)
    policy = machinepolicy.load()
    effective = machinepolicy.apply(wanted, policy)
    for section, key, value in asked:
        if getattr(getattr(effective, section), key) != value:
            raise policy.refusal(
                f"{section}.{key}", f"{section}.{key} is locked by the machine policy"
            )
    held = set(policy.locked())
    kept: dict[str, Any] = {}
    for section, values in changes.items():
        if isinstance(values, dict):
            values = {k: v for k, v in values.items() if f"{section}.{k}" not in held}
            if not values:
                continue
        kept[section] = values
    return kept
