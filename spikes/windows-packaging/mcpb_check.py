"""POC-7: start the server of an UNPACKED .mcpb the way a host would.

    mcpb_check.py <unpacked-dir> --source <server-dir-before-pack> --out report.json

Reads manifest.json, expands ``${__dirname}``, runs the MCP handshake over stdio
and lists the files that ``mcpb pack`` left out. Not a Claude Desktop test.
"""

import argparse
import asyncio
import json
import sys
import tempfile
from pathlib import Path

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

REQUIRED_TOOLS = {"list_dir", "compute_checksum", "record_document", "execute_plan"}


def files_under(root: Path) -> set[str]:
    return {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}


async def handshake(params: StdioServerParameters) -> list[str]:
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            return sorted(t.name for t in (await session.list_tools()).tools)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("unpacked", type=Path)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    root = args.unpacked.resolve()
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    config = manifest["server"]["mcp_config"]

    def expand(value: str) -> str:
        return value.replace("${__dirname}", str(root))

    command = expand(config["command"])
    result: dict[str, object] = {
        "server_type": manifest["server"]["type"],
        "command": config["command"],
        "dropped_by_pack": sorted(files_under(args.source) - files_under(root / "server")),
        "ok": False,
    }
    try:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as cwd:
            params = StdioServerParameters(
                command=command, args=[expand(a) for a in config.get("args", [])], cwd=cwd
            )
            tools = asyncio.run(asyncio.wait_for(handshake(params), timeout=180))
        result["tools"] = tools
        missing = sorted(REQUIRED_TOOLS - set(tools))
        result["missing_tools"] = missing
        result["ok"] = not missing
    except Exception as exc:  # recorded as evidence, then reported by the exit code
        result["error"] = f"{type(exc).__name__}: {exc}"
    args.out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(args.out.read_text(encoding="utf-8"))
    sys.exit(0 if result["ok"] else 1)


if __name__ == "__main__":
    main()
