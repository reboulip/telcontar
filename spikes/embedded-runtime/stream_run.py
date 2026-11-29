"""Run the two-step skill and stream the tokens to stdout.

Without ``--base-url``: the local stub and a throwaway keyring (nothing leaves the machine).
With ``--base-url``: a real endpoint, key read from the OS keyring (``keystore.py set``).
A local endpoint (Ollama) is the same: ``--base-url http://localhost:11434/v1``.
The POC-2 server only simulates plans: no file is changed.
"""

import argparse
import asyncio
import contextlib
import os
import sys
import tempfile
from pathlib import Path
from typing import Any

import keystore
from fastmcp.client.elicitation import ElicitResult
from pydantic_ai import Agent
from pydantic_ai.messages import (
    FunctionToolCallEvent,
    FunctionToolResultEvent,
    PartDeltaEvent,
    PartStartEvent,
    TextPart,
    TextPartDelta,
)
from runtime import build_agent, build_model, build_toolset, server_transport
from stub_llm import StubLLM

PROMPT = (
    "Load the skill tct-poc-plan and follow it. To learn real file paths, preview the existing "
    "plan plan-sirh-001, then put one of its operations in a new plan. Preview it, then apply it."
)


async def stream(agent: Agent, prompt: str, out: Any = sys.stdout) -> dict[str, Any]:
    """Print events as they come; return what was seen."""
    seen: dict[str, Any] = {"text_chunks": [], "calls": [], "results": {}, "output": None}

    def emit(text: str) -> None:
        seen["text_chunks"].append(text)
        out.write(text)
        out.flush()

    async with agent.run_stream_events(prompt) as events:
        async for event in events:
            if isinstance(event, PartStartEvent) and isinstance(event.part, TextPart):
                if event.part.content:
                    emit(event.part.content)
            elif isinstance(event, PartDeltaEvent) and isinstance(event.delta, TextPartDelta):
                emit(event.delta.content_delta)
            elif isinstance(event, FunctionToolCallEvent):
                seen["calls"].append(event.part.tool_name)
                out.write(f"\n[tool] {event.part.tool_name}\n")
            elif isinstance(event, FunctionToolResultEvent):
                seen["results"][event.part.tool_name] = event.part.content
            elif type(event).__name__ == "AgentRunResultEvent":
                seen["output"] = event.result.output
    out.write("\n")
    return seen


async def ask_user(message: str, response_type: Any, params: Any, context: Any) -> Any:
    print(f"\n[approval] {message}")
    answer = await asyncio.to_thread(input, "approve? [y/N] ")
    if answer.strip().lower() in ("y", "yes", "o", "oui"):
        return {"approve": True, "note": ""}
    return ElicitResult(action="decline")


async def run(args: argparse.Namespace, tmp: Path) -> None:
    stub = contextlib.nullcontext()
    if not args.base_url:
        keystore.use_temp_backend(tmp)
        keystore.set_api_key("sk-stub-not-a-real-key")
        stub = StubLLM(reject="tools")
        args.model, args.reasoning_effort = "gpt-5", args.reasoning_effort or "low"
    with stub as server:
        base_url = args.base_url or f"{server.url}/v1"
        model = build_model(
            base_url, keystore.get_api_key(), args.model, args.api_version, args.reasoning_effort
        )
        # Without a terminal, only the stub run approves by itself.
        unattended = _auto_decline if args.base_url else _auto_accept
        handler = ask_user if sys.stdin.isatty() else unattended
        transport = server_transport({"HOME": str(tmp), "TCT_HOME": str(tmp)}, "--lang", args.lang)
        toolset = build_toolset(transport, handler)
        async with toolset:
            seen = await stream(build_agent(model, toolset), args.prompt)
        print(f"tool calls: {seen['calls']}")
        print(f"plan_apply: {seen['results'].get('plan_apply')}")
        print(f"reasoning_effort downgrades: {model.downgrades}")


async def _auto_accept(message: str, response_type: Any, params: Any, context: Any) -> Any:
    print(f"\n[approval, non-interactive: accepted] {message}")
    return {"approve": True, "note": ""}


async def _auto_decline(message: str, response_type: Any, params: Any, context: Any) -> Any:
    print(f"\n[approval, non-interactive: declined] {message}")
    return ElicitResult(action="decline")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", help="real endpoint (default: local stub)")
    parser.add_argument("--model", default=os.environ.get("TCT_POC_MODEL", "gpt-5"))
    parser.add_argument("--api-version", help="Azure OpenAI only")
    parser.add_argument("--reasoning-effort")
    parser.add_argument("--lang", default="en", choices=["en", "fr", "de"])
    parser.add_argument("--prompt", default=PROMPT)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        asyncio.run(run(args, Path(tmp)))


if __name__ == "__main__":
    main()
