"""MCP Apps: the views as ``ui://tct/<page>`` resources, one app-only tool per page that the view
calls, and the view token (and local browser link) added to the results that open a view.

No ``from __future__ import annotations``: the SDK evaluates tool annotations.
"""

from typing import Any

from mcp.server.apps import Apps, ResourceCsp, client_supports_apps
from mcp.server.mcpserver import Context
from mcp_types import CallToolResult, TextContent, ToolAnnotations

from telcontar.core import views
from telcontar.core.errors import TctError
from telcontar.web import pages

PREFIX = "view_"
VIEW_LINK = {
    "en": "Review it in your browser: {url}",
    "fr": "À relire dans votre navigateur : {url}",
    "de": "Im Browser prüfen: {url}",
}


def build_apps(relay: Any) -> Apps:
    """The ``Apps`` extension. ``relay`` is the server's connection to the daemon; its ``waiting``
    counts the plans a ``plan_wait`` polls."""
    apps = Apps()

    def bind(page: str) -> None:
        uri = f"ui://tct/{page}"
        apps.add_html_resource(uri, pages.html(page), title=f"tct {page}", csp=ResourceCsp())

        @apps.tool(
            resource_uri=uri,
            visibility=["app"],
            name=f"{PREFIX}{page}",
            title=f"Act in the {page} view",
            annotations=ToolAnnotations(read_only_hint=False, open_world_hint=False),
        )
        async def act(
            ctx: Context,
            view: str,
            id: str,
            action: str = "load",
            args: dict[str, Any] | None = None,
            token: str | None = None,
            kb: str | None = None,
        ) -> CallToolResult:
            """For the view only: load its data or send one act of the user."""
            wire = {"kb": kb, "view": view, "id": id, "action": action, "args": args or {}}
            result = await relay.call(ctx, "view.act", {**wire, "token": token})
            # A plan_wait running now gives the model the answer: the view sends no message then.
            if (
                view == "plan"
                and relay.waiting[id] > 0
                and isinstance(result.structured_content, dict)
            ):
                result.structured_content = {**result.structured_content, "heard": True}
            return result

    for page in sorted({view.page for view in views.VIEWS.values()}):  # never the app page
        bind(page)
    return apps


async def hide_app_tools(ctx: Any, call_next: Any) -> Any:
    """Middleware: the app-only tools are not listed to a client that shows no views
    (``visibility`` is only a hint to the host, so a model could otherwise see them)."""
    result = await call_next(ctx)
    if ctx.method != "tools/list" or client_supports_apps(ctx):
        return result
    if isinstance(result, dict):
        result["tools"] = [t for t in result["tools"] if not t["name"].startswith(PREFIX)]
    else:
        result.tools = [t for t in result.tools if not t.name.startswith(PREFIX)]
    return result


async def with_view(
    relay: Any,
    ctx: Context,
    result: CallToolResult,
    view: str,
    obj_id: str,
    lang: str,
    kb: str | None = None,
) -> CallToolResult:
    """``result`` opening ``view`` on ``obj_id``: the bridge token in ``_meta`` (the view reads it,
    the model does not), and a browser link for a client that shows no views. A view is a
    convenience: any failure leaves the result as it was."""
    if result.is_error:
        return result
    asked = {"view": view, "id": obj_id, "kb": kb}
    try:
        signed = await relay.request(ctx, "view.token", {**asked, "scope": "bridge"})
        result.meta = {
            **(result.meta or {}),
            "telcontar/view": {"view": view, "id": obj_id, **signed},
        }
        if not client_supports_apps(ctx):
            link = await relay.request(ctx, "view.link", asked)
            text = VIEW_LINK[lang].format(url=link["url"])
            result.content = [*result.content, TextContent(type="text", text=text)]
            # Code-mode clients (opencode) hand the model only the structured part.
            if isinstance(result.structured_content, dict):
                result.structured_content = {**result.structured_content, "view_link": text}
    except TctError:
        pass  # no daemon (in process), or a base that cannot be reached
    return result
