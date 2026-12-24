"""Drive ``tct mcp`` with an SDK 1.x client. Run by ``test_sdk_v1_client.py`` in this folder's own
environment (the repository environment holds SDK v2), never by pytest directly.

    python drive.py <server python> <TCT_HOME> <base folder>

Prints one JSON object ``{check name: bool}``; the test fails on any false.
"""

import asyncio
import json
import os
import sys

from mcp import ClientSession, StdioServerParameters, types
from mcp.client.stdio import stdio_client
from pydantic import AnyUrl

STATUS = "tct://kb/status"


async def main(server_python: str, home: str, base: str) -> dict[str, bool]:
    checks: dict[str, bool] = {}
    env = {k: v for k, v in os.environ.items() if k != "TCT_IN_PROCESS"} | {"TCT_HOME": home}
    params = StdioServerParameters(
        command=server_python, args=["-m", "telcontar", "mcp", "--kb", base], env=env
    )
    updates: asyncio.Queue[str] = asyncio.Queue()

    async def on_message(message: object) -> None:
        if isinstance(message, types.ServerNotification) and isinstance(
            message.root, types.ResourceUpdatedNotification
        ):
            await updates.put(str(message.root.params.uri))

    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write, message_handler=on_message) as session:
            init = await session.initialize()
            checks["initialize and instructions"] = "kb_status" in (init.instructions or "")
            tools = {t.name: t for t in (await session.list_tools()).tools}
            checks["every tool has an output schema"] = all(t.outputSchema for t in tools.values())
            hints = ("readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint")
            checks["every tool has the 4 annotations"] = all(
                getattr(t.annotations, h) is not None for t in tools.values() for h in hints
            )
            status = await session.call_tool("kb_status", {})
            checks["kb_status is structured"] = status.structuredContent["v"] == 1
            error = await session.call_tool("job_status", {"job_id": "01M965EHFXJD00QV0K0WE0G535"})
            checks["structured error"] = bool(error.isError) and (
                error.structuredContent["code"] == "job_not_found"
            )
            read = await session.read_resource(AnyUrl(STATUS))
            checks["read resource"] = json.loads(read.contents[0].text)["v"] == 1
            await session.subscribe_resource(AnyUrl(STATUS))
            job = (await session.call_tool("kb_scan", {})).structuredContent["job_id"]
            try:
                checks["resources/subscribe update"] = (
                    await asyncio.wait_for(updates.get(), 20) == STATUS
                )
            except TimeoutError:
                checks["resources/subscribe update"] = False
            for _ in range(300):
                state = (await session.call_tool("job_status", {"job_id": job})).structuredContent
                if state["state"] not in ("queued", "running"):
                    break
                await asyncio.sleep(0.1)
            checks["scan job succeeded"] = state["state"] == "succeeded"
            page = (await session.call_tool("doc_list", {"limit": 2})).structuredContent
            rest = (
                await session.call_tool("doc_list", {"cursor": page["next_cursor"]})
            ).structuredContent
            checks["pagination"] = len(page["items"]) == 2 and len(rest["items"]) >= 1
    return checks


if __name__ == "__main__":
    print(json.dumps(asyncio.run(main(*sys.argv[1:4]))))
