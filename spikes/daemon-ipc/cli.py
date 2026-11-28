"""Toy `tct` CLI over KbClient. Every command prints one JSON object."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from typing import Any

import endpoint as ep
from kbclient import DaemonClient, InProcessClient, KbClient
from protocol import RpcError


def parse() -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="tct-poc6")
    parser.add_argument("--in-process", action="store_true", help="no daemon (tests, debugging)")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("ping")
    commands.add_parser("status")
    insert = commands.add_parser("insert")
    insert.add_argument("--writer", required=True)
    insert.add_argument("--count", type=int, default=1)
    job = commands.add_parser("job")
    job.add_argument("action", choices=["start", "status", "cancel"])
    job.add_argument("job_id", nargs="?")
    job.add_argument("--steps", type=int, default=10)
    job.add_argument("--step-ms", type=int, default=100)
    job.add_argument("--not-resumable", action="store_true")
    job.add_argument("--wait", action="store_true")
    daemon = commands.add_parser("daemon")
    daemon.add_argument("action", choices=["start", "status", "stop"])
    return parser.parse_args()


def show(value: Any) -> None:
    print(json.dumps(value), flush=True)


async def run(args: argparse.Namespace) -> int:
    endpoint = ep.resolve()
    client: KbClient
    if args.in_process:
        client = await InProcessClient.open(endpoint)
    else:
        autostart = not (args.command == "daemon" and args.action != "start")
        client = DaemonClient(endpoint, autostart=autostart)
    try:
        match args.command:
            case "ping":
                result = await client.call("rpc.ping")
                show(result | {"daemon": getattr(client, "info", None)})
            case "status":
                show(await client.call("kb.status"))
            case "insert":
                show({"client_pid": os.getpid()})
                for number in range(args.count):
                    await client.call("kb.insert", {"writer": args.writer, "value": number})
                show({"inserted": args.count})
            case "job" if args.action == "start":
                job_id = await client.job_start(
                    steps=args.steps, step_ms=args.step_ms, resumable=not args.not_resumable
                )
                show({"job_id": job_id, "client_pid": os.getpid()})
                if args.wait:  # poll: subscribing after the start could miss the last event
                    status = {"state": "running"}
                    while status["state"] == "running":
                        await asyncio.sleep(0.05)
                        status = await client.job_status(job_id)
                        show(status)
            case "job" if args.action == "status":
                show(await client.job_status(args.job_id))
            case "job":
                show(await client.job_cancel(args.job_id))
            case "daemon":
                if args.action == "start":
                    await client.call("rpc.ping")
                method = "daemon.stop" if args.action == "stop" else "daemon.status"
                show(await client.call(method))
    except RpcError as exc:
        show({"error": {"code": exc.code, "message": exc.message, "hint": exc.hint}})
        return 1
    except ConnectionError as exc:
        show({"error": {"message": str(exc)}})
        return 1
    finally:
        await client.aclose()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(run(parse())))
