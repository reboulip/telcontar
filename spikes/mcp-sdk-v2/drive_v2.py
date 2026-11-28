"""Drive server.py with the SDK v2 client: stdio and HTTP, modern and handshake protocol."""

import asyncio
import contextlib
import json
import sys
import warnings

import mcp_types as types
from drive_common import SERVER, SERVER_PYTHON, Results, http_server
from mcp import Client, StdioServerParameters
from mcp.client import advertise

# resources/subscribe is deprecated in v2 but is what handshake-era clients use.
warnings.filterwarnings("ignore", message="resources/")
R = Results()
APPS = [advertise("io.modelcontextprotocol/ui", {"mimeTypes": ["text/html;profile=mcp-app"]})]
STATUS = "tct://kb/status"
TITLES = {"en": "Health check", "fr": "Bilan de santé", "de": "Gesundheitscheck"}
PLAN = "plan-sirh-001"


class Elicitor:
    def __init__(self) -> None:
        self.reply = types.ElicitResult(action="accept", content={"approve": True, "note": "ok"})
        self.seen: list = []

    async def __call__(self, context, params):
        self.seen.append(params)
        return self.reply


async def wait_job(client, job_id: str) -> dict:
    for _ in range(100):
        job = (await client.call_tool("job_status", {"job_id": job_id})).structured_content
        if job["state"] != "running":
            return job
        await asyncio.sleep(0.1)
    return job


async def new_plan(client) -> tuple[str, str]:
    plan_id = (await client.call_tool("plan_create", {})).structured_content["plan_id"]
    op = {"op": "move", "path": "Vrac/CCTP_SIRH_v3.docx", "dest_dir": "01 - Cadrage"}
    await client.call_tool("plan_add_ops", {"plan_id": plan_id, "ops": [op]})
    preview = (await client.call_tool("plan_preview", {"plan_id": plan_id})).structured_content
    return plan_id, preview["confirm_token"]


async def subscription(client, modern: bool, updates: asyncio.Queue, combo: str) -> None:
    """Subscribe to the status resource, run a scan, expect one resource-updated event."""
    try:
        if modern:
            async with client.listen(resource_subscriptions=[STATUS]) as sub:
                await client.call_tool("kb_scan", {})
                event = await asyncio.wait_for(anext(aiter(sub)), 5)
                R.check(combo, "resource subscription (listen)", str(event.uri) == STATUS, event)
        else:
            await client.subscribe_resource(STATUS)
            await client.call_tool("kb_scan", {})
            uri = await asyncio.wait_for(updates.get(), 5)
            R.check(combo, "resource subscription (subscribe)", uri == STATUS, uri)
            await client.unsubscribe_resource(STATUS)
    except Exception as exc:
        R.check(combo, "resource subscription", False, repr(exc))


async def core(target, mode: str, combo: str) -> None:
    updates: asyncio.Queue = asyncio.Queue()

    async def on_message(message) -> None:
        if isinstance(message, types.ResourceUpdatedNotification):
            await updates.put(str(message.params.uri))

    elicitor = Elicitor()
    async with Client(
        target(), mode=mode, elicitation_callback=elicitor, message_handler=on_message
    ) as client:
        version = client.protocol_version
        modern = version >= "2026-07-28"
        R.check(combo, "connect", True, version)
        R.check(combo, "server instructions", "kb_status" in (client.instructions or ""))
        caps = client.server_capabilities
        R.check(combo, "capability resources.subscribe", bool(caps.resources.subscribe))
        advertised = "io.modelcontextprotocol/ui" in (caps.extensions or {})
        if modern:
            R.check(combo, "capability extensions has ui", advertised, caps.extensions)
        else:
            R.gap(combo, "capability extensions has ui", advertised, caps.extensions)

        tools = {t.name: t for t in (await client.list_tools()).tools}
        R.check(
            combo, "tools listed, plan_decide hidden", "plan_decide" not in tools, sorted(tools)
        )
        bad = [n for n, t in tools.items() if not t.output_schema]
        R.check(combo, "every tool has an output schema", not bad, bad)
        hints = ("read_only_hint", "destructive_hint", "idempotent_hint", "open_world_hint")
        bad = [n for n, t in tools.items() if any(getattr(t.annotations, h) is None for h in hints)]
        R.check(combo, "every tool has the 4 annotations", not bad, bad)
        R.check(combo, "plan_apply destructive", tools["plan_apply"].annotations.destructive_hint)
        ui = (tools["plan_preview"].meta or {}).get("ui", {})
        R.check(combo, "plan_preview _meta.ui", ui.get("resourceUri") == "ui://tct/plan", ui)
        R.check(
            combo,
            "resolver param not in input schema",
            "approval" not in tools["plan_apply"].input_schema["properties"],
        )

        result = await client.call_tool("kb_status", {})
        R.check(
            combo,
            "structured content + text",
            result.structured_content["documents"]["total"] == 9 and bool(result.content),
        )
        error = await client.call_tool("kb_status", {"kb": "nope"})
        R.check(
            combo,
            "structured error {code,message,hint}",
            error.is_error and set(error.structured_content) == {"code", "message", "hint"},
            error.structured_content,
        )
        invalid = await client.call_tool("job_status", {})
        R.check(
            combo,
            "bad arguments -> isError (SDK text, no code)",
            invalid.is_error and invalid.structured_content is None,
            invalid.content[0].text.splitlines()[0],
        )

        read = await client.read_resource(STATUS)
        R.check(combo, "read tct://kb/status", json.loads(read.contents[0].text)["kb"] == "sirh")
        view = (await client.read_resource("ui://tct/plan")).contents[0]
        R.check(
            combo,
            "read ui:// app resource",
            view.mime_type == "text/html;profile=mcp-app" and "<" in view.text,
            view.mime_type,
        )
        resources = [str(r.uri) for r in (await client.list_resources()).resources]
        R.check(combo, "resources listed", STATUS in resources and "ui://tct/plan" in resources)

        prompt = (await client.list_prompts()).prompts[0]
        R.check(combo, "prompt title (en)", prompt.title == TITLES["en"], prompt.title)
        got = await client.get_prompt("check", {"instructions": "XYZ"})
        text = got.messages[0].content.text
        R.check(combo, "get prompt with argument", "tct-check" in text and "XYZ" in text)

        await subscription(client, modern, updates, combo)

        job = (await client.call_tool("kb_scan", {})).structured_content
        done = await wait_job(client, job["job_id"])
        R.check(combo, "job tool -> job_status done", done["state"] == "done", done)
        job = (await client.call_tool("kb_scan", {})).structured_content
        cancelled = await client.call_tool("job_cancel", {"job_id": job["job_id"]})
        R.check(combo, "job_cancel", cancelled.structured_content["state"] == "cancelled")

        # elicitation: accept on the fixture plan
        early = await client.call_tool("plan_apply", {"plan_id": PLAN})
        R.check(
            combo,
            "apply before preview refused",
            early.is_error and early.structured_content["code"] == "plan_not_approved",
        )
        preview = (await client.call_tool("plan_preview", {"plan_id": PLAN})).structured_content
        R.check(
            combo,
            "preview: long path + deviation + token",
            len(preview["checks"]["long_paths"]) == 1
            and preview["summary"]["deviations"] == 1
            and bool(preview["confirm_token"]),
        )
        try:
            applied = await client.call_tool("plan_apply", {"plan_id": PLAN})
            data = applied.structured_content
            R.check(
                combo,
                "elicitation accept applies",
                not applied.is_error and data["approved_by"] == "elicitation",
                data,
            )
            schema = elicitor.seen[-1].requested_schema
            R.check(combo, "form schema flat", set(schema["properties"]) == {"approve", "note"})
            asked = len(elicitor.seen)
            again = await client.call_tool("plan_apply", {"plan_id": PLAN})
            R.check(
                combo,
                "re-apply idempotent, no new question",
                not again.is_error and len(elicitor.seen) == asked,
            )
            for label, reply in (
                ("decline", types.ElicitResult(action="decline")),
                ("cancel", types.ElicitResult(action="cancel")),
                ("approve=false", types.ElicitResult(action="accept", content={"approve": False})),
            ):
                plan_id, _ = await new_plan(client)
                elicitor.reply = reply
                refused = await client.call_tool("plan_apply", {"plan_id": plan_id})
                state = await client.call_tool("plan_preview", {"plan_id": plan_id})
                R.check(
                    combo,
                    f"elicitation {label} leaves plan pending",
                    refused.is_error and state.structured_content["state"] == "previewed",
                    refused.structured_content or refused.content[0].text,
                )
        except Exception as exc:
            R.check(combo, "elicitation", False, repr(exc))


async def two_step(target, mode: str, combo: str) -> None:
    """A client without elicitation: confirm_token is required."""
    async with Client(target(), mode=mode) as client:
        plan_id, token = await new_plan(client)
        refused = await client.call_tool("plan_apply", {"plan_id": plan_id})
        R.check(
            combo,
            "two-step: no token -> approval_required",
            refused.is_error and refused.structured_content["code"] == "approval_required",
            refused.structured_content or refused.content[0].text,
        )
        applied = await client.call_tool("plan_apply", {"plan_id": plan_id, "confirm_token": token})
        R.check(
            combo,
            "two-step: token applies",
            not applied.is_error and applied.structured_content["approved_by"] == "two_step",
        )
        plan_id, token = await new_plan(client)
        hidden = await client.call_tool(
            "plan_decide", {"plan_id": plan_id, "decision": "approve", "confirm_token": token}
        )
        R.check(
            combo,
            "plan_decide refused for non-Apps client",
            hidden.is_error and hidden.structured_content["code"] == "not_supported",
        )


async def apps_client(target, mode: str, combo: str) -> None:
    async with Client(target(), mode=mode, extensions=APPS) as client:
        tools = {t.name: t for t in (await client.list_tools()).tools}
        visibility = (tools.get("plan_decide") and tools["plan_decide"].meta or {}).get("ui", {})
        R.check(
            combo,
            "Apps client sees plan_decide (app-only)",
            visibility.get("visibility") == ["app"],
            visibility,
        )
        plan_id, token = await new_plan(client)
        decided = await client.call_tool(
            "plan_decide",
            {"plan_id": plan_id, "decision": "approve", "confirm_token": token},
        )
        applied = await client.call_tool("plan_apply", {"plan_id": plan_id})
        R.check(
            combo,
            "app decision then apply",
            not decided.is_error and applied.structured_content["approved_by"] == "app",
            applied.structured_content,
        )


async def languages(make_target) -> None:
    for lang in ("en", "fr", "de"):
        async with Client(make_target(lang)) as client:
            prompt = (await client.list_prompts()).prompts[0]
            body = (await client.get_prompt("check")).messages[0].content.text
            R.check(
                f"lang-{lang}",
                "translated title, description, body, instructions",
                prompt.title == TITLES[lang]
                and bool(prompt.description)
                and "tct-check" in body
                and "tct-check" in client.instructions,
                f"{prompt.title} | {prompt.description}",
            )


async def suite(target, mode: str, combo: str) -> None:
    for part in (core, two_step, apps_client):
        try:
            await asyncio.wait_for(part(target, mode, combo), 60)
        except Exception as exc:
            R.check(combo, f"{part.__name__} aborted", False, repr(exc))


def stdio(*args: str):
    return lambda: StdioServerParameters(command=SERVER_PYTHON, args=[SERVER, *args])


async def main() -> None:
    for mode, era in (("auto", "modern"), ("legacy", "legacy")):
        await suite(stdio(), mode, f"stdio-{era}")
        # A fresh server per era: the fixture plan can be applied only once.
        with http_server() as url:
            await suite(lambda url=url: url, mode, f"http-{era}")
    await languages(
        lambda lang: StdioServerParameters(command=SERVER_PYTHON, args=[SERVER, "--lang", lang])
    )


if __name__ == "__main__":
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(main())
    sys.exit(R.save("results-v2.json"))
