"""``tct mcp`` end to end, with the SDK v2 client over stdio: the contract of the facade."""

from __future__ import annotations

import asyncio
import base64
import json
import re
import sqlite3
import statistics
import subprocess
import sys
import time
import warnings
from pathlib import Path

import mcp_types as types
import pytest
from mcp import Client
from PIL import Image

from telcontar.core.home import TctHome
from telcontar.daemon.client import DaemonClient
from telcontar.daemon.spawn import pid_alive
from telcontar.mcp.strings import INSTRUCTIONS
from tests.daemon.conftest import daemon_pid, hard_kill
from tests.mcp.conftest import in_memory, server_params
from tests.support.scan import build_tree


async def _scanned_base(home: TctHome, tmp_path: Path, files: int = 4) -> Path:
    base = tmp_path / "base"
    build_tree(base, files)
    async with DaemonClient(home) as daemon:
        await daemon.call("kb.init", {"path": str(base)})
        created = await daemon.open_kb(base)
        started = await daemon.call("kb.scan", {"kb": created["kb_id"]})
        await daemon.job_wait(started["job_id"], 60)
    return base


def test_the_instructions_fit_the_budget_in_every_language() -> None:
    assert set(INSTRUCTIONS) == {"en", "fr", "de"}
    for text in INSTRUCTIONS.values():
        assert len(text) <= 1200  # about 400 tokens
        assert "kb_status" in text and "job_status" not in text.split("kb_status")[0]


async def test_every_tool_declares_annotations_and_an_output_schema(daemon_home: TctHome) -> None:
    async with Client(in_memory(daemon_home)) as client:
        tools = (await client.list_tools()).tools
        assert {tool.name for tool in tools} >= {"kb_status"}
        for tool in tools:
            hints = tool.annotations
            assert hints is not None, tool.name
            assert None not in (
                hints.read_only_hint,
                hints.destructive_hint,
                hints.idempotent_hint,
                hints.open_world_hint,
            ), tool.name
            assert hints.open_world_hint is False
            assert tool.output_schema, tool.name
            assert tool.description, tool.name
            text = tool.description
            assert "tct://" not in text or "kb_read" in text or tool.name == "kb_read", tool.name
        assert daemon_pid(daemon_home) is None  # listing tools did not start the daemon


@pytest.mark.parametrize("lang", ["en", "fr", "de"])
async def test_the_instructions_come_in_the_asked_language(daemon_home: TctHome, lang: str) -> None:
    async with Client(server_params(daemon_home, "--lang", lang)) as client:
        assert client.instructions == INSTRUCTIONS[lang]


async def test_kb_status_relays_to_the_daemon_for_a_named_base(
    daemon_home: TctHome, tmp_path: Path
) -> None:
    base = await _scanned_base(daemon_home, tmp_path)
    async with Client(in_memory(daemon_home)) as client:
        reply = await client.call_tool("kb_status", {"kb": str(base)})
        assert not reply.is_error
        assert reply.structured_content["documents"]["tracked"] == 4
        assert reply.structured_content["v"] == 1
        assert "4 documents" in reply.content[0].text
        # clients that show the model only the text part still get every fact
        assert json.loads(reply.content[0].text.split("\n", 1)[1]) == reply.structured_content


async def test_a_call_that_names_no_base_uses_the_base_of_the_current_folder(
    daemon_home: TctHome, tmp_path: Path
) -> None:
    base = await _scanned_base(daemon_home, tmp_path)
    async with Client(server_params(daemon_home, cwd=base)) as client:
        reply = await client.call_tool("kb_status", {})
        assert reply.structured_content["documents"]["tracked"] == 4
    async with Client(server_params(daemon_home, "--kb", str(base), cwd=tmp_path)) as client:
        reply = await client.call_tool("kb_status", {})
        assert reply.structured_content["documents"]["tracked"] == 4


async def test_the_facade_is_one_more_client_of_the_daemon(
    daemon_home: TctHome, tmp_path: Path
) -> None:
    base = await _scanned_base(daemon_home, tmp_path)
    async with Client(in_memory(daemon_home, cwd=base)) as client:
        await client.call_tool("kb_status", {})
        async with DaemonClient(daemon_home) as daemon:
            assert (await daemon.call("daemon.status"))["clients"] == 2  # it and this one


async def test_errors_are_structured_with_a_stable_code(
    daemon_home: TctHome, tmp_path: Path
) -> None:
    async with Client(server_params(daemon_home, cwd=tmp_path)) as client:
        nowhere = await client.call_tool("kb_status", {})  # no base here and none open
        assert nowhere.is_error
        assert set(nowhere.structured_content) >= {"code", "message", "hint"}
        relative = await client.call_tool("kb_status", {"kb": "some/folder"})
        assert relative.is_error and relative.structured_content["code"] == "invalid_argument"


async def test_a_daemon_restart_is_invisible_to_a_read(
    daemon_home: TctHome, tmp_path: Path
) -> None:
    base = await _scanned_base(daemon_home, tmp_path)
    async with Client(server_params(daemon_home, cwd=base)) as client:
        first = await client.call_tool("kb_status", {})
        assert not first.is_error
        old = daemon_pid(daemon_home)
        assert old is not None
        hard_kill(old)
        second = await client.call_tool("kb_status", {})
        assert not second.is_error
        assert second.structured_content["documents"]["tracked"] == 4
        assert pid_alive(daemon_pid(daemon_home) or 0)
        assert daemon_pid(daemon_home) != old


def test_the_server_imports_nothing_heavy() -> None:
    code = (
        "import sys, telcontar.mcp.server;"
        "heavy = [m for m in ('telcontar.core.engine', 'duckdb', 'lxml', 'onnxruntime', "
        "'openpyxl', 'pypdfium2', 'pydantic_ai', 'openai', 'fastmcp') if m in sys.modules];"
        "print(heavy)"
    )
    out = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    ).stdout
    assert out.strip() == "[]"


async def test_the_first_answer_comes_fast_and_without_a_daemon(daemon_home: TctHome) -> None:
    started = time.monotonic()
    async with Client(server_params(daemon_home)) as client:
        assert client.instructions
        elapsed = time.monotonic() - started
    # wide on purpose: the suite runs in parallel on a busy runner. The slow test below holds the
    # budget gates (median < 2 s, worst < 3 s)
    assert elapsed < 10.0, elapsed
    assert daemon_pid(daemon_home) is None


@pytest.mark.slow
async def test_twenty_starts_stay_near_the_budget(daemon_home: TctHome) -> None:
    """Budget (amended at gate G2, 2026-12-08): median < 2 s, worst < 3 s, on a machine that imports
    the MCP SDK in 0.95 s. A slower machine gets the same share more.
    shortcut: a slower SDK also widens the limit; pin a figure per SDK version if it grows."""
    imports = []
    for _ in range(5):
        started = time.monotonic()
        subprocess.run([sys.executable, "-c", "import mcp.server.mcpserver"], check=True)
        imports.append(time.monotonic() - started)
    slower = max(1.0, statistics.median(imports) / 0.95)
    times = []
    for _ in range(20):
        started = time.monotonic()
        async with Client(server_params(daemon_home)) as client:
            assert client.instructions
        times.append(time.monotonic() - started)
    assert statistics.median(times) < 2.0 * slower, (slower, times)
    assert max(times) < 3.0 * slower, (slower, times)


# -- AF4 / AF5: the read surface, jobs, resources, subscriptions ------------------------------

TOOLS = {
    "kb_init", "kb_scan", "kb_status", "kb_dashboard", "kb_read", "profile_draft", "kb_log", "doc_list", "doc_get", "doc_text", "doc_image",
    "job_status", "job_cancel", "plan_create", "plan_add_ops", "plan_preview", "plan_apply", "plan_wait",
    "doc_set_metadata", "doc_set_state", "note_save", "kb_duplicates", "search", "analyze",
    "graph_query", "graph_show", "graph_upsert", "ku_upsert", "discovery_sample", "discovery_save",
    "taxonomy_save",
    "placement_suggest",
    "placement_plan", "naming_apply",
    "policy_propose",
    "placement_set",
    "placement_review",
    "bundle_candidates",
    "kb_export",
    "capitalise_list",
    "capitalise_set",
    "capitalise_review",
    "capitalise_plan",
    "bundle_upsert",
    "bundle_review",
    "contradiction_resolve",
    "sheet_review",
}  # fmt: skip


@pytest.mark.parametrize("name", ["mcp-tools.md", "mcp-tools.fr.md", "mcp-tools.de.md"])
def test_the_reference_page_has_one_heading_per_tool(name: str) -> None:
    page = Path(__file__).parents[2] / "docs" / "reference" / name
    headings = set(re.findall(r"^### `(\w+)`$", page.read_text("utf-8"), re.MULTILINE))
    assert headings == TOOLS, {"missing": TOOLS - headings, "stale": headings - TOOLS}


async def _job_done(client: Client, job_id: str) -> dict:
    for _ in range(300):
        job = (await client.call_tool("job_status", {"job_id": job_id})).structured_content
        if job["state"] not in ("queued", "running"):
            return job
        await asyncio.sleep(0.1)
    raise AssertionError(job)


async def test_the_whole_read_surface_is_listed_with_its_annotations(daemon_home: TctHome) -> None:
    async with Client(in_memory(daemon_home)) as client:
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}
        assert set(tools) == TOOLS
        read_only = {name for name, tool in tools.items() if tool.annotations.read_only_hint}
        assert read_only == {
            "kb_status", "kb_log", "doc_list", "doc_get", "doc_text", "doc_image", "job_status",
            "kb_duplicates", "search", "graph_query", "capitalise_list", "plan_wait",
            "bundle_review", "graph_show", "kb_dashboard", "kb_read",
            "profile_draft", "placement_review", "capitalise_review", "sheet_review",
        }  # fmt: skip
        destructive = {n for n, t in tools.items() if t.annotations.destructive_hint}
        # the tools that change files: an approved plan, or the renames of an approved convention
        assert destructive == {"plan_apply", "naming_apply"}
        templates = {
            t.uri_template for t in (await client.list_resource_templates()).resource_templates
        }
        assert templates == {
            "tct://kb/{view}",
            "tct://doc/{doc}",
            "tct://doc/{doc}/text",
            "tct://job/{job_id}",
            "tct://concept/{concept}",
            "tct://bundle/{bundle_id}",
        }


async def test_kb_read_gives_what_the_resource_gives(daemon_home: TctHome, tmp_path: Path) -> None:
    build_tree(tmp_path / "views", 1)
    async with Client(in_memory(daemon_home, cwd=tmp_path)) as client:
        await client.call_tool("kb_init", {"path": str(tmp_path / "views")})
        for view in ("profile", "taxonomy", "readme", "glossary", "memory", "check", "policy"):
            told = await client.call_tool("kb_read", {"view": view})
            assert not told.is_error, told.content
            resource = await client.read_resource(f"tct://kb/{view}")
            assert told.structured_content == {
                "view": view,
                "content": json.loads(resource.contents[0].text),
            }
        assert (await client.call_tool("kb_read", {"view": "log"})).is_error  # kb_log pages it

        started = (await client.call_tool("profile_draft", {})).structured_content
        header = started["file"]["header"]
        assert header["extends"] == "generic" and started["file"]["json_schema"]["properties"]
        header["document_types"] = [{"id": "Not A Slug"}]
        told = (await client.call_tool("profile_draft", {"header": header})).structured_content
        assert told["check"]["errors"][0]["pointer"].startswith("/document_types/0")
        header["document_types"] = [{"id": "payslip"}]
        told = (await client.call_tool("profile_draft", {"header": header})).structured_content
        assert told["check"]["valid"] and "payslip" in told["check"]["document_types"]
        assert not (tmp_path / "views/.tct/profile.md").exists()


async def test_a_base_is_created_scanned_read_and_its_text_is_logged(
    daemon_home: TctHome, tmp_path: Path
) -> None:
    base = tmp_path / "fresh"
    build_tree(base, 5)
    Image.new("RGB", (60, 40), "white").save(base / "page.png")
    async with Client(server_params(daemon_home, cwd=tmp_path)) as client:
        created = (await client.call_tool("kb_init", {"path": str(base)})).structured_content
        kb = created["kb_id"]
        started = await client.call_tool("kb_scan", {"kb": kb})
        assert not started.is_error
        job = await _job_done(client, started.structured_content["job_id"])
        assert job["state"] == "succeeded", job
        again = await client.call_tool("kb_scan", {"kb": str(base)})  # a base by its root path
        await _job_done(client, again.structured_content["job_id"])

        page = (await client.call_tool("doc_list", {"kb": kb, "limit": 2})).structured_content
        assert len(page["items"]) == 2 and page["next_cursor"]
        rest = (
            await client.call_tool("doc_list", {"kb": kb, "cursor": page["next_cursor"]})
        ).structured_content
        assert len(rest["items"]) == 4 and rest["next_cursor"] is None
        first = page["items"][0]
        detail = (
            await client.call_tool("doc_get", {"kb": kb, "doc": first["doc_id"]})
        ).structured_content
        assert detail["path"] == first["path"]
        text = await client.call_tool("doc_text", {"kb": kb, "doc": first["path"]})
        assert not text.is_error and text.structured_content["chars"] > 0
        image = await client.call_tool("doc_image", {"kb": kb, "doc": "page.png"})
        words, picture = image.content
        assert (picture.type, picture.mime_type) == ("image", "image/jpeg")
        assert base64.b64decode(picture.data).startswith(b"\xff\xd8")
        assert (image.structured_content["width"], image.structured_content["pages"]) == (60, 1)
        assert "data" not in image.structured_content and picture.data not in words.text
        log = (await client.call_tool("kb_log", {"kb": kb, "limit": 1})).structured_content
        assert len(log["events"]) == 1 and log["next_cursor"]

    with sqlite3.connect(f"file:{daemon_home.kb_dir(kb) / 'state.db'}?mode=ro", uri=True) as db:
        rows = db.execute("SELECT actor, destination, chars FROM egress").fetchall()
    assert len(rows) == 2 and rows[0][0].startswith("mcp:") and rows[0][1] == "runtime_llm"


async def test_a_running_job_can_be_cancelled_and_an_unknown_one_is_not_found(
    daemon_home: TctHome, tmp_path: Path
) -> None:
    base = tmp_path / "big"
    build_tree(base, 5)
    async with Client(in_memory(daemon_home, cwd=tmp_path)) as client:
        kb = (await client.call_tool("kb_init", {"path": str(base)})).structured_content["kb_id"]
        job_id = (await client.call_tool("kb_scan", {"kb": kb})).structured_content["job_id"]
        cancelled = await client.call_tool("job_cancel", {"job_id": job_id})
        assert not cancelled.is_error  # idempotent: a job that already ended is left as it is
        assert (await _job_done(client, job_id))["state"] in ("cancelled", "succeeded")
        missing = await client.call_tool("job_status", {"job_id": "01M965EHFXJD00QV0K0WE0G535"})
        assert missing.is_error and missing.structured_content["code"] == "job_not_found"


async def test_resources_return_the_same_json_as_the_tools(
    daemon_home: TctHome, tmp_path: Path
) -> None:
    base = await _scanned_base(daemon_home, tmp_path)
    async with Client(in_memory(daemon_home, cwd=base)) as client:
        status = json.loads((await client.read_resource("tct://kb/status")).contents[0].text)
        tool = (await client.call_tool("kb_status", {})).structured_content
        assert status["documents"] == tool["documents"]
        log = json.loads((await client.read_resource("tct://kb/log")).contents[0].text)
        assert log["events"]
        item = (await client.call_tool("doc_list", {})).structured_content["items"][0]
        doc = json.loads(
            (await client.read_resource(f"tct://doc/{item['doc_id']}")).contents[0].text
        )
        assert doc["doc_id"] == item["doc_id"]
        text = json.loads(
            (await client.read_resource(f"tct://doc/{item['doc_id']}/text")).contents[0].text
        )
        assert text["chars"] > 0


@pytest.mark.parametrize("mode", ["auto", "legacy"])  # 2026-07-28 listen, 2025-11-25 subscribe
async def test_a_subscriber_hears_about_a_finished_scan_in_both_protocol_eras(
    daemon_home: TctHome, tmp_path: Path, mode: str
) -> None:
    base = tmp_path / "watched"
    build_tree(base, 4)
    updates: asyncio.Queue[str] = asyncio.Queue()

    async def on_message(message: object) -> None:
        if isinstance(message, types.ResourceUpdatedNotification):
            await updates.put(str(message.params.uri))

    async with Client(
        server_params(daemon_home, cwd=tmp_path), mode=mode, message_handler=on_message
    ) as client:
        kb = (await client.call_tool("kb_init", {"path": str(base)})).structured_content["kb_id"]
        with warnings.catch_warnings():
            warnings.filterwarnings("ignore", message="resources/")  # deprecated, still served
            if mode == "legacy":
                await client.subscribe_resource("tct://kb/status")
                await _scan_and_wait(client, kb)
            else:
                async with client.listen(resource_subscriptions=["tct://kb/status"]) as stream:
                    await _scan_and_wait(client, kb)
                    event = await asyncio.wait_for(anext(aiter(stream)), 10)
                    assert str(event.uri) == "tct://kb/status"
                return
        assert await asyncio.wait_for(updates.get(), 10) == "tct://kb/status"


async def _scan_and_wait(client: Client, kb: str) -> None:
    job_id = (await client.call_tool("kb_scan", {"kb": kb})).structured_content["job_id"]
    await _job_done(client, job_id)


async def test_stable_error_codes_reach_the_client_with_their_data(
    daemon_home: TctHome, tmp_path: Path
) -> None:
    base = tmp_path / "busy"
    build_tree(base, 1200)
    async with Client(in_memory(daemon_home, cwd=tmp_path)) as client:
        kb = (await client.call_tool("kb_init", {"path": str(base)})).structured_content["kb_id"]
        first = await client.call_tool("kb_scan", {"kb": kb})
        second = await client.call_tool("kb_scan", {"kb": kb})
        if second.is_error:  # the first scan still runs: job_running names the job to follow
            assert second.structured_content["code"] == "job_running"
            assert second.structured_content["data"]["job_id"] == first.structured_content["job_id"]
        profile = await client.call_tool("kb_init", {"path": str(tmp_path), "profile": "nope"})
        assert profile.is_error and profile.structured_content["code"] == "invalid_argument"
        unknown = await client.call_tool("kb_status", {"kb": "01M965EHFXJD00QV0K0WE0G535"})
        assert unknown.is_error and unknown.structured_content["code"] == "kb_not_found"
        await _job_done(client, first.structured_content["job_id"])


async def test_a_daemon_restart_keeps_the_base_named_by_dash_dash_kb(
    daemon_home: TctHome, tmp_path: Path
) -> None:
    base = await _scanned_base(daemon_home, tmp_path)
    elsewhere = tmp_path / "elsewhere"  # the host's folder is not the base
    elsewhere.mkdir()
    async with Client(server_params(daemon_home, "--kb", str(base), cwd=elsewhere)) as client:
        assert not (await client.call_tool("kb_status", {})).is_error
        old = daemon_pid(daemon_home)
        assert old is not None
        hard_kill(old)
        again = await client.call_tool("kb_status", {})
        assert not again.is_error and again.structured_content["documents"]["tracked"] == 4


async def test_a_plan_is_built_and_previewed_through_the_tools(
    daemon_home: TctHome, tmp_path: Path
) -> None:
    base = await _scanned_base(daemon_home, tmp_path)
    async with Client(in_memory(daemon_home, cwd=base)) as client:
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}
        for name in ("plan_create", "plan_add_ops", "plan_preview"):
            assert not tools[name].annotations.read_only_hint
            assert not tools[name].annotations.destructive_hint
        created = (
            await client.call_tool("plan_create", {"title": "tidy", "rationale": "r"})
        ).structured_content
        plan_id = created["plan_id"]
        ops = [
            {"op": "mkdir", "path": "Archive"},
            {"op": "move", "path": "docs/file-0.txt", "dest_dir": "Archive"},
        ]
        added = await client.call_tool("plan_add_ops", {"plan_id": plan_id, "ops": ops})
        assert not added.is_error and added.structured_content["op_count"] == 2
        shown = (await client.call_tool("plan_preview", {"plan_id": plan_id})).structured_content
        assert shown["ok"] and shown["state"] == "previewed" and shown["confirm_token"]
        assert [c["to"] for c in shown["changes"]] == ["Archive", "Archive/file-0.txt"]
        assert (base / "docs/file-0.txt").is_file()  # a preview moves nothing


async def test_a_bad_plan_op_comes_back_as_a_structured_error(
    daemon_home: TctHome, tmp_path: Path
) -> None:
    base = await _scanned_base(daemon_home, tmp_path)
    async with Client(in_memory(daemon_home, cwd=base)) as client:
        plan_id = (
            await client.call_tool("plan_create", {"title": "x", "rationale": "r"})
        ).structured_content["plan_id"]
        bad = {"op": "move", "path": "docs/file-0.txt", "dest_dir": "../elsewhere"}
        reply = await client.call_tool("plan_add_ops", {"plan_id": plan_id, "ops": [bad]})
        assert reply.is_error
        assert reply.structured_content["code"] == "invalid_argument"
        assert reply.structured_content["data"]["errors"][0]["code"] == "path_outside_base"
