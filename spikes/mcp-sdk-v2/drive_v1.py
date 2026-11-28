"""Drive the v2 server with an SDK 1.x client (run with the client-v1 environment)."""

import asyncio
import json
import sys
from importlib.metadata import version

from drive_common import SERVER, SERVER_PYTHON, Results, http_server
from mcp import ClientSession, StdioServerParameters, types
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamablehttp_client
from pydantic import AnyUrl

R = Results()
STATUS = "tct://kb/status"
PLAN = "plan-sirh-001"


async def exercise(read, write, combo: str) -> None:
    updates: asyncio.Queue = asyncio.Queue()
    replies = [types.ElicitResult(action="accept", content={"approve": True})]

    async def on_elicit(context, params):
        return replies[0]

    async def on_message(message) -> None:
        if isinstance(message, types.ServerNotification):
            if isinstance(message.root, types.ResourceUpdatedNotification):
                await updates.put(str(message.root.params.uri))

    async with ClientSession(
        read, write, elicitation_callback=on_elicit, message_handler=on_message
    ) as session:
        init = await session.initialize()
        R.check(combo, "initialize", True, f"{init.protocolVersion}, mcp {version('mcp')}")
        R.check(combo, "server instructions", "kb_status" in (init.instructions or ""))
        tools = {t.name: t for t in (await session.list_tools()).tools}
        R.check(combo, "list tools (output schema)", all(t.outputSchema for t in tools.values()))
        result = await session.call_tool("kb_status", {})
        R.check(combo, "call tool", result.structuredContent["documents"]["total"] == 9)
        error = await session.call_tool("kb_status", {"kb": "nope"})
        R.check(combo, "structured error", error.isError and error.structuredContent["code"])
        read_status = await session.read_resource(AnyUrl(STATUS))
        R.check(combo, "read resource", json.loads(read_status.contents[0].text)["kb"] == "sirh")
        view = (await session.read_resource(AnyUrl("ui://tct/plan"))).contents[0]
        R.check(combo, "read ui:// resource", view.mimeType == "text/html;profile=mcp-app")
        prompt = (await session.list_prompts()).prompts[0]
        R.check(combo, "list prompts with title", prompt.title == "Health check", prompt.title)
        got = await session.get_prompt("check", {})
        R.check(combo, "get prompt", "tct-check" in got.messages[0].content.text)

        await session.subscribe_resource(AnyUrl(STATUS))
        job = (await session.call_tool("kb_scan", {})).structuredContent
        try:
            uri = await asyncio.wait_for(updates.get(), 5)
        except TimeoutError:
            uri = None
        R.check(combo, "resources/subscribe update", uri == STATUS, uri)
        state = (await session.call_tool("job_status", {"job_id": job["job_id"]})).structuredContent
        R.check(combo, "job_status", state["state"] in ("running", "done"), state)

        await session.call_tool("plan_preview", {"plan_id": PLAN})
        applied = await session.call_tool("plan_apply", {"plan_id": PLAN})
        R.check(
            combo,
            "form elicitation during tool call",
            not applied.isError and applied.structuredContent["approved_by"] == "elicitation",
            applied.structuredContent,
        )


async def main() -> None:
    params = StdioServerParameters(command=SERVER_PYTHON, args=[SERVER])
    try:
        async with stdio_client(params) as (read, write):
            await asyncio.wait_for(exercise(read, write, "v1-stdio"), 60)
    except Exception as exc:
        R.check("v1-stdio", "aborted", False, repr(exc))
    try:
        with http_server() as url:
            async with streamablehttp_client(url) as (read, write, _):
                await asyncio.wait_for(exercise(read, write, "v1-http"), 60)
    except Exception as exc:
        R.check("v1-http", "aborted", False, repr(exc))


if __name__ == "__main__":
    asyncio.run(main())
    sys.exit(R.save("results-v1.json"))
