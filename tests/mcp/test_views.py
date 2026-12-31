"""The plan view over MCP: who sees the app-only tool, what a result carries, and approval."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from mcp import Client
from mcp.client import advertise

from telcontar.core.home import TctHome
from telcontar.daemon.client import DaemonClient
from tests.mcp.conftest import in_memory, server_params
from tests.mcp.test_approval import previewed
from tests.mcp.test_server import _scanned_base

APPS = advertise("io.modelcontextprotocol/ui", {"mimeTypes": ["text/html;profile=mcp-app"]})


async def test_a_client_with_views_gets_the_token_in_meta_and_can_approve(
    daemon_home: TctHome, tmp_path: Path
) -> None:
    base = await _scanned_base(daemon_home, tmp_path)
    async with Client(server_params(daemon_home, cwd=base), extensions=[APPS]) as client:
        tools = {t.name: t for t in (await client.list_tools()).tools}
        assert tools["view_plan"].meta["ui"]["visibility"] == ["app"]
        assert tools["plan_preview"].meta["ui"]["resourceUri"] == "ui://tct/plan"
        page = await client.read_resource("ui://tct/plan")
        assert page.contents[0].mime_type == "text/html;profile=mcp-app"

        plan_id, token = await previewed(client)
        shown = await client.call_tool("plan_preview", {"plan_id": plan_id})
        view: dict[str, Any] = shown.meta["telcontar/view"]
        assert view["token"] and view["token"] not in str(shown.structured_content)
        assert not any("127.0.0.1" in c.text for c in shown.content)  # it shows the view itself

        asked = {"view": "plan", "id": plan_id, "kb": view["kb"]}
        loaded = await client.call_tool("view_plan", asked)
        assert loaded.structured_content["data"]["state"] == "previewed"
        act = {**asked, "action": "approve", "args": {"confirm_token": token}}
        refused = await client.call_tool("view_plan", act)
        assert refused.is_error and refused.structured_content["code"] == "approval_required"
        done = await client.call_tool("view_plan", {**act, "token": view["token"]})
        assert done.structured_content["data"]["state"] in ("approved", "applying", "applied")
        # approving in the view applies the plan; the model learns it with plan_wait
        waited = (await client.call_tool("plan_wait", {"plan_id": plan_id})).structured_content
        assert (
            waited["answered"] and waited["state"] in ("applying", "applied") and waited["job_id"]
        )


async def test_plan_wait_returns_the_rejection_note(daemon_home: TctHome, tmp_path: Path) -> None:
    base = await _scanned_base(daemon_home, tmp_path)
    async with Client(in_memory(daemon_home, cwd=base), extensions=[APPS]) as client:
        plan_id, _ = await previewed(client)
        shown = await client.call_tool("plan_preview", {"plan_id": plan_id})
        view: dict[str, Any] = shown.meta["telcontar/view"]
        asked = {"view": "plan", "id": plan_id, "kb": view["kb"], "token": view["token"]}
        revision = shown.structured_content["revision"]
        args = {"revision": revision, "note": "keep the 2025 files"}
        await client.call_tool("view_plan", {**asked, "action": "reject", "args": args})
        waited = (await client.call_tool("plan_wait", {"plan_id": plan_id})).structured_content
        assert waited["answered"] and waited["rejection"]["note"] == "keep the 2025 files"


async def test_an_act_heard_by_a_running_plan_wait_says_so(
    daemon_home: TctHome, tmp_path: Path
) -> None:
    """Gate G4, R-02: the view sends the conversation no message when plan_wait answers."""
    base = await _scanned_base(daemon_home, tmp_path)
    async with Client(in_memory(daemon_home, cwd=base), extensions=[APPS]) as client:
        plan_id, _ = await previewed(client)
        shown = await client.call_tool("plan_preview", {"plan_id": plan_id})
        view: dict[str, Any] = shown.meta["telcontar/view"]
        asked = {"view": "plan", "id": plan_id, "kb": view["kb"], "token": view["token"]}
        args = {"revision": shown.structured_content["revision"], "note": "no"}
        alone = await client.call_tool("view_plan", {**asked, "action": "load"})
        assert "heard" not in alone.structured_content
        waiting = asyncio.create_task(client.call_tool("plan_wait", {"plan_id": plan_id}))
        await asyncio.sleep(0.5)
        done = await client.call_tool("view_plan", {**asked, "action": "reject", "args": args})
        assert done.structured_content["heard"] is True
        assert (await waiting).structured_content["answered"]


async def test_a_client_without_views_gets_a_browser_link_and_no_view_tool(
    daemon_home: TctHome, tmp_path: Path
) -> None:
    base = await _scanned_base(daemon_home, tmp_path)
    async with Client(in_memory(daemon_home, cwd=base)) as client:
        assert "view_plan" not in {t.name for t in (await client.list_tools()).tools}
        plan_id, _ = await previewed(client)
        shown = await client.call_tool("plan_preview", {"plan_id": plan_id})
        text = " ".join(c.text for c in shown.content)
        assert "http://127.0.0.1:" in text and f"/ui/plan/{plan_id}?t=" in text
        assert f"/ui/plan/{plan_id}?t=" in shown.structured_content["view_link"]  # code mode


async def test_saving_a_taxonomy_and_proposing_a_policy_open_their_views(
    daemon_home: TctHome, tmp_path: Path
) -> None:
    base = await _scanned_base(daemon_home, tmp_path)
    async with Client(in_memory(daemon_home, cwd=base), extensions=[APPS]) as client:
        tools = {t.name: t for t in (await client.list_tools()).tools}
        uris = {
            name: tools[name].meta["ui"]["resourceUri"]
            for name in ("taxonomy_save", "policy_propose", "placement_review", "bundle_upsert")
        }
        assert uris == {
            "taxonomy_save": "ui://tct/taxonomy",
            "policy_propose": "ui://tct/plan",
            "placement_review": "ui://tct/review",
            "bundle_upsert": "ui://tct/bundle",
        }
        # paged or batched by the model: each call would open one more view (issue #96)
        for name in ("capitalise_list", "capitalise_set", "placement_suggest", "placement_set"):
            assert "ui" not in (tools[name].meta or {}), name
        body = {"categories": [{"id": "text", "name": "Text"}]}
        saved = await client.call_tool("taxonomy_save", {"taxonomy": body})
        view: dict[str, Any] = saved.meta["telcontar/view"]
        asked = {"view": view["view"], "id": view["id"], "kb": view["kb"]}
        loaded = await client.call_tool("view_taxonomy", asked)
        assert loaded.structured_content["data"]["version"] == 1

        rules = {"structure": {"taxonomy_version": 1}}
        proposed = await client.call_tool("policy_propose", {"policy": rules, "rationale": "r"})
        view = proposed.meta["telcontar/view"]
        asked = {"view": view["view"], "id": view["id"], "kb": view["kb"]}
        loaded = await client.call_tool("view_plan", asked)
        assert loaded.structured_content["view"] == "policy"


async def test_only_the_view_pages_are_mcp_apps_never_the_app_page() -> None:
    from telcontar.core import views
    from telcontar.mcp.server import build_server

    async def factory(_name: str) -> Any:
        raise AssertionError("listing needs no base")

    async with Client(build_server(factory), extensions=[APPS]) as client:
        tools = {t.name for t in (await client.list_tools()).tools if t.name.startswith("view_")}
        uris = {str(r.uri) for r in (await client.list_resources()).resources}
    pages = {view.page for view in views.VIEWS.values()}
    assert tools == {f"view_{page}" for page in pages} and "view_app" not in tools
    assert "ui://tct/app" not in uris and {f"ui://tct/{page}" for page in pages} <= uris


async def test_a_plan_with_nothing_to_approve_opens_no_view(
    daemon_home: TctHome, tmp_path: Path
) -> None:
    """ADR-40: the model applies it at once and reports in one line, with no view or link."""
    from telcontar.core.userconfig import update_user_config

    update_user_config(daemon_home, {"approval": {"mode": "never"}})
    base = await _scanned_base(daemon_home, tmp_path)
    async with Client(in_memory(daemon_home, cwd=base)) as client:
        plan_id, _ = await previewed(client)
        shown = await client.call_tool("plan_preview", {"plan_id": plan_id})
        assert shown.structured_content["approval"]["required"] is False
        assert not (shown.meta or {}).get("telcontar/view")
        assert "view_link" not in shown.structured_content
        assert "127.0.0.1" not in " ".join(c.text for c in shown.content)


async def test_the_bundle_review_opens_the_review_view_once(
    daemon_home: TctHome, tmp_path: Path
) -> None:
    base = await _scanned_base(daemon_home, tmp_path)
    async with Client(in_memory(daemon_home, cwd=base), extensions=[APPS]) as client:
        tools = {t.name: t for t in (await client.list_tools()).tools}
        assert tools["bundle_review"].meta["ui"]["resourceUri"] == "ui://tct/review"
        shown = await client.call_tool("bundle_review", {})
        assert not shown.is_error, shown.structured_content
        assert shown.structured_content["kind"] == "bundles"
        assert shown.meta["telcontar/view"]["token"]


async def test_the_sheet_review_opens_the_review_view_and_the_view_loads(
    daemon_home: TctHome, tmp_path: Path
) -> None:
    base = await _scanned_base(daemon_home, tmp_path)
    async with Client(in_memory(daemon_home, cwd=base), extensions=[APPS]) as client:
        shown = await client.call_tool("sheet_review", {})
        meta = shown.meta["telcontar/view"]
        assert (meta["view"], meta["id"]) == ("sheet", "current")
        loaded = await client.call_tool("view_review", {"view": "sheet", "id": "current"})
        assert loaded.structured_content["data"] == {"kind": "sheet", "rows": []}


async def test_graph_show_opens_the_subgraph_of_the_cited_ids(
    daemon_home: TctHome, tmp_path: Path
) -> None:
    base = await _scanned_base(daemon_home, tmp_path)
    async with Client(in_memory(daemon_home, cwd=base), extensions=[APPS]) as client:
        tools = {t.name: t for t in (await client.list_tools()).tools}
        assert tools["graph_show"].meta["ui"]["resourceUri"] == "ui://tct/subgraph"
        listed = (await client.call_tool("doc_list", {"limit": 5})).structured_content
        cited = [d["doc_id"] for d in listed["items"]][:2]
        shown = await client.call_tool("graph_show", {"ids": cited})
        assert not shown.is_error, shown.structured_content
        assert shown.structured_content["seeds"] == cited
        assert shown.meta["telcontar/view"]["view"] == "subgraph"
        too_many = await client.call_tool("graph_show", {"ids": [str(n) for n in range(51)]})
        assert too_many.is_error


async def test_kb_dashboard_opens_the_dashboard_of_the_base(
    daemon_home: TctHome, tmp_path: Path
) -> None:
    base = await _scanned_base(daemon_home, tmp_path)
    async with Client(in_memory(daemon_home, cwd=base), extensions=[APPS]) as client:
        tools = {t.name: t for t in (await client.list_tools()).tools}
        assert tools["kb_dashboard"].meta["ui"]["resourceUri"] == "ui://tct/dashboard"
        assert "ui" not in (tools["kb_status"].meta or {})  # the status a model reads opens nothing
        shown = await client.call_tool("kb_dashboard", {})
        assert not shown.is_error, shown.structured_content
        assert shown.structured_content["documents"]["tracked"] > 0
        assert shown.meta["telcontar/view"]["view"] == "dashboard"
        assert shown.meta["telcontar/view"]["id"] == "current"


async def test_a_run_in_several_batches_shows_one_view(
    daemon_home: TctHome, tmp_path: Path
) -> None:
    """Issue #96: the review opened again at each batch."""
    base = await _scanned_base(daemon_home, tmp_path)
    async with Client(in_memory(daemon_home, cwd=base), extensions=[APPS]) as client:

        async def call(name: str, **args: Any) -> Any:
            result = await client.call_tool(name, args)
            assert not result.is_error, result.structured_content
            seen.append((name, bool((result.meta or {}).get("telcontar/view"))))
            return result.structured_content

        seen: list[tuple[str, bool]] = []
        body = {"categories": [{"id": "text", "name": "Text"}]}
        await call("taxonomy_save", taxonomy=body)
        async with DaemonClient(daemon_home, client="cli") as person:
            kb = (await person.call("kb.open", {"path": str(base)}))["kb_id"]
            await person.call("taxonomy.save", {"kb": kb, "status": "validated"})
            started = await person.call("placement.suggest", {"kb": kb})
            run_id = (await person.job_wait(started["job_id"], 60))["result"]["run_id"]
        seen.clear()
        rows = (await call("placement_suggest", run_id=run_id))["page"]["rows"]
        assert len(rows) >= 2
        for row in rows:  # one batch each
            item = {"doc": row["doc_id"], "category": "text", "confidence": 0.5}
            await call("placement_set", placements=[item], run_id=run_id, model="m")
            await call(
                "capitalise_set", items=[{"doc": row["doc_id"], "value": 0.5, "justification": "w"}]
            )
        listed = await call("placement_review", run_id=run_id)
        assert listed["kind"] == "ventilation" and listed["total"] == len(rows)
        assert (await call("capitalise_review"))["kind"] == "capitalisation"
        assert [name for name, opened in seen if opened] == [
            "placement_review",
            "capitalise_review",
        ]
