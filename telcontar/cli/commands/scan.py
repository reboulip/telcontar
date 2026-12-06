"""``tct scan``: look at every file of the base and update the records."""

from __future__ import annotations

from typing import Any

from telcontar.cli.app import JsonOpt, KbOpt, app, console, open_kb, run
from telcontar.core.client import KbClient
from telcontar.core.errors import ErrorCode, TctError


@app.command()
def scan(kb: KbOpt = None, as_json: JsonOpt = False) -> None:
    """Scan the base (a scan a crash interrupted is resumed) and print its summary."""

    async def work(client: KbClient) -> dict[str, Any]:
        opened = await open_kb(client, kb)
        started = await client.call("kb.scan", {"kb": opened["kb_id"]})
        status = await client.job_wait(started["job_id"])
        if status["state"] != "succeeded":
            error = status.get("error") or {}
            raise TctError(
                ErrorCode(error["code"])
                if error.get("code") in list(ErrorCode)
                else ErrorCode.internal,
                str(error.get("message") or f"the scan ended {status['state']}"),
                str(error.get("hint") or "Run `tct scan` again: it resumes where it stopped."),
            )
        return dict(status["result"])

    def render(result: dict[str, Any]) -> None:
        counts = result["counts"]
        shown = ", ".join(f"{n} {name}" for name, n in counts.items() if n)
        console().print(f"scan done: {shown or 'no document'}")
        for error in result.get("errors", []):
            console().print(f"  could not read {error['path']}: {error['reason']}", markup=False)

    run(as_json, work, render)
