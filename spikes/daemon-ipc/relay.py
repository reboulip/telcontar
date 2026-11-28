"""Stdio MCP server that holds no state: every tool maps to a daemon method."""

from __future__ import annotations

import json
from typing import Any

import endpoint as ep
from kbclient import DaemonClient
from mcp.server.fastmcp import FastMCP
from protocol import RpcError

server = FastMCP("tct-poc6", instructions="Toy relay to the telcontar daemon.", log_level="ERROR")
client = DaemonClient(ep.resolve())  # connects (and starts the daemon) on the first tool call


async def daemon(method: str, params: dict[str, Any] | None = None) -> Any:
    try:
        return await client.call(method, params)
    except RpcError as exc:
        error = {"code": exc.code, "message": exc.message, "hint": exc.hint}
        raise ValueError(json.dumps(error)) from exc


@server.tool()
async def relay_noop() -> dict[str, Any]:
    """Answer without the daemon (latency baseline)."""
    return {"pong": True}


@server.tool()
async def kb_ping() -> dict[str, Any]:
    """Round trip to the daemon."""
    return await daemon("rpc.ping")


@server.tool()
async def kb_status() -> dict[str, Any]:
    """Note and job counts."""
    return await daemon("kb.status")


@server.tool()
async def daemon_status() -> dict[str, Any]:
    """Which daemon answers."""
    return await daemon("daemon.status")


@server.tool()
async def note_add(writer: str, value: str) -> dict[str, Any]:
    """Write one row through the daemon."""
    return await daemon("kb.insert", {"writer": writer, "value": value})


@server.tool()
async def job_start(steps: int = 10, step_ms: int = 100) -> dict[str, Any]:
    """Start a toy job; poll job_status."""
    return await daemon("job.start", {"steps": steps, "step_ms": step_ms})


@server.tool()
async def job_status(job_id: str) -> dict[str, Any]:
    """Job progress."""
    return await daemon("job.status", {"job_id": job_id})


@server.tool()
async def job_cancel(job_id: str) -> dict[str, Any]:
    """Cancel a job."""
    return await daemon("job.cancel", {"job_id": job_id})


if __name__ == "__main__":
    server.run()
