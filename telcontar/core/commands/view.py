"""``view.token``, ``view.load`` and ``view.act``: what the shared views call (MCP Apps and the
local page). No tool exposes them to a model."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from telcontar.core import commands, views
from telcontar.core.commands import command
from telcontar.core.context import CallContext
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.repository.base import KnowledgeBase


class ViewParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    view: str
    id: str


class TokenParams(ViewParams):
    scope: Literal["link", "bridge"]
    """``boot`` and ``app`` tokens come from the daemon's own pages, never from a call."""


class ActParams(ViewParams):
    action: str
    args: dict[str, Any] = Field(default_factory=dict)
    token: str | None = Field(default=None, description="The bridge token of the view.")


class ViewToken(BaseModel):
    token: str
    kb: str
    lang: str


class ViewData(BaseModel):
    view: str
    id: str
    kb: str
    lang: str
    data: dict[str, Any]
    opened: dict[str, Any] | None = None
    """What a read action opened (a record, a text); ``data`` is then empty: the view keeps its."""
    then: dict[str, Any] | None = None
    """What the second command of an action answered (``Action.then``)."""


def _kb(ctx: CallContext) -> KnowledgeBase:
    if not isinstance(ctx.kb, KnowledgeBase):
        raise TctError(ErrorCode.internal, "an open base has an unexpected type")
    return ctx.kb


def _view(name: str) -> views.View:
    if (view := views.VIEWS.get(name)) is None:
        raise TctError(ErrorCode.invalid_argument, f"there is no view {name!r}")
    return view


def _lang(ctx: CallContext) -> str:
    return str(_kb(ctx).settings.lang or ctx.config.language or "en")


def _run(ctx: CallContext, method: str, params: dict[str, Any]) -> dict[str, Any]:
    """Call a command in this call's context, so it sees the same actor and lock."""
    target = commands.get(method)
    if target is None:
        raise TctError(ErrorCode.not_supported, f"unknown method: {method}")
    try:
        validated = target.params.model_validate(params)
    except ValidationError as exc:
        raise TctError(
            ErrorCode.invalid_argument, f"invalid arguments for {method}: {exc}"
        ) from exc
    value = target.handler(ctx, validated)
    return dict(value.model_dump(mode="json"))


def _target(view: views.View, obj_id: str) -> dict[str, str]:
    return {view.id_param: obj_id} if view.id_param else {}


def _data(ctx: CallContext, name: str, obj_id: str) -> ViewData:
    view = _view(name)
    data = _run(ctx, view.load, {**view.load_params, **_target(view, obj_id)})
    return ViewData(view=name, id=obj_id, kb=_kb(ctx).kb_id, lang=_lang(ctx), data=data)


@command("view.token", params=TokenParams, result=ViewToken, read_only=True)
def view_token(ctx: CallContext, params: TokenParams) -> ViewToken:
    """A signed token for one view of one object."""
    _view(params.view)
    kb_id = _kb(ctx).kb_id
    token = views.mint(params.scope, params.view, kb_id, params.id, ctx.now().timestamp())
    return ViewToken(token=token, kb=kb_id, lang=_lang(ctx))


# Not read-only: loading a plan view previews the plan, which stores the confirm_token.
@command("view.load", params=ViewParams, result=ViewData, read_only=False)
def view_load(ctx: CallContext, params: ViewParams) -> ViewData:
    """The data a view shows."""
    return _data(ctx, params.view, params.id)


@command("view.act", params=ActParams, result=ViewData, read_only=False)
def view_act(ctx: CallContext, params: ActParams) -> ViewData:
    """One act of the user in a view, then the data again. From an MCP client the bridge token of
    that very view is required: only the view holds it, not the model."""
    view = _view(params.view)
    if params.action == "load":
        return _data(ctx, params.view, params.id)
    action = view.actions.get(params.action)
    if action is None or set(params.args) - set(action.args):
        raise TctError(
            ErrorCode.invalid_argument,
            f"the view {params.view!r} has no action {params.action!r} with these arguments",
        )
    wire: dict[str, Any] = {**params.args, **({} if action.read else _target(view, params.id))}
    if ctx.actor.startswith("mcp:"):
        now = ctx.now().timestamp()
        kb_id = _kb(ctx).kb_id
        if not views.check(params.token or "", "bridge", params.view, kb_id, params.id, now):
            raise TctError(
                ErrorCode.approval_required,
                "this act needs the user in the view",
                "Ask the user to use the view, `tct` or the app.",
                {"actor": ctx.actor, "reason": "person_needed"},
            )
        if not action.read:
            wire["via"] = "view"
    if action.read:
        opened = _run(ctx, action.method, wire)
        kb_id, lang = _kb(ctx).kb_id, _lang(ctx)
        return ViewData(view=params.view, id=params.id, kb=kb_id, lang=lang, data={}, opened=opened)
    _run(ctx, action.method, wire)
    after = None
    if action.then is not None and (then := commands.get(action.then)) is not None:
        fields = then.params.model_fields
        after = _run(ctx, action.then, {k: v for k, v in wire.items() if k in fields})
    return _data(ctx, params.view, params.id).model_copy(update={"then": after})
