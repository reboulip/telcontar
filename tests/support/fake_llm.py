"""A local OpenAI-compatible provider for tests (stdlib, 127.0.0.1), ported from the POC-4 stub.

It is not a model: a ``policy`` reads the conversation and returns the next tool call or the
final text. It serves ``/chat/completions`` (streamed or not; the Azure path ends the same way)
and ``/responses`` (not streamed), returns ``usage`` and records every request.

``reject`` (the 400s the ``reasoning_effort`` ladder must survive): ``off``; ``param`` (400
while an effort is sent); ``tools`` (400 while tools come with an effort other than "none");
``always-tools`` (``tools``, and "none" too); ``needs-none`` (400 while tools come without
the effort "none": a model that reasons by default).
"""

from __future__ import annotations

import itertools
import json
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

FINAL_TEXT = "Done. This text arrives in several streamed chunks."
OUTPUT_TOKENS = 7


@dataclass
class Turn:
    """What a policy sees: the tools offered, the user's first message and the tool results so
    far, in order (a facade result ``summary\\nJSON`` is parsed to its JSON)."""

    tools: list[str]
    prompt: str
    results: list[tuple[str, Any]] = field(default_factory=list)

    def result(self, tool: str) -> Any:
        found = [value for name, value in self.results if name == tool]
        return found[-1] if found else None


# a tool call, with the text the model says before it if any
Step = tuple[str, dict[str, Any]] | tuple[str, dict[str, Any], str]
Policy = Callable[[Turn], "Step | str"]


def script(*steps: Step, final: str = FINAL_TEXT) -> Policy:
    """Call ``steps`` in order, one per request, then answer ``final``."""

    def policy(turn: Turn) -> Step | str:
        done = len(turn.results)
        return steps[done] if done < len(steps) and turn.tools else final

    return policy


def parse_result(content: Any) -> Any:
    if isinstance(content, list):  # content parts
        content = "".join(p.get("text", "") for p in content if isinstance(p, dict))
    if not isinstance(content, str):
        return content
    for text in (content, content.partition("\n")[2]):
        try:
            return json.loads(text)
        except ValueError:
            continue
    return content


def _text(content: Any) -> str:
    if isinstance(content, list):
        return "".join(p.get("text", "") for p in content if isinstance(p, dict))
    return content if isinstance(content, str) else ""


def _chat_turn(request: dict[str, Any]) -> Turn:
    messages = request.get("messages") or []
    names = {c["id"]: c["function"]["name"] for m in messages for c in m.get("tool_calls") or []}
    prompt = next((_text(m.get("content")) for m in messages if m.get("role") == "user"), "")
    tools = [t["function"]["name"] for t in request.get("tools") or []]
    results = [
        (names.get(m.get("tool_call_id"), "?"), parse_result(m.get("content")))
        for m in messages
        if m.get("role") == "tool"
    ]
    return Turn(tools, prompt, results)


def _responses_turn(request: dict[str, Any]) -> Turn:
    items = request.get("input")
    items = [{"role": "user", "content": items}] if isinstance(items, str) else items or []
    names = {i["call_id"]: i["name"] for i in items if i.get("type") == "function_call"}
    prompt = next((_text(i.get("content")) for i in items if i.get("role") == "user"), "")
    tools = [t["name"] for t in request.get("tools") or [] if t.get("type") == "function"]
    results = [
        (names.get(i.get("call_id"), "?"), parse_result(i.get("output")))
        for i in items
        if i.get("type") == "function_call_output"
    ]
    return Turn(tools, prompt, results)


NO_CHOICES = "<no choices>"
"""A policy returns it for a completion with no choices, as some gateways send now and then."""


class FakeLLM:
    def __init__(
        self, policy: Policy | None = None, reject: str = "off", key: str | None = None
    ) -> None:
        self.policy = policy or script(("kb_status", {}))
        self.reject = reject
        self.key = key  # when set, any other key gets a 401
        self.limited: list[str | None] = []
        """One 429 per entry before the next answers, with this ``Retry-After`` (``None``: without)."""
        self.requests: list[dict[str, Any]] = []
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:
                pass

            def do_POST(self) -> None:
                body = self.rfile.read(int(self.headers["Content-Length"])).decode()
                fake.handle(self, self.path, json.loads(body), body)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}/v1"

    # -- requests --------------------------------------------------------------------------

    def handle(self, http: Any, path: str, request: dict[str, Any], body: str) -> None:
        responses = path.rstrip("/").endswith("/responses")
        if responses:
            turn = _responses_turn(request)
            effort = (request.get("reasoning") or {}).get("effort")
        else:
            turn = _chat_turn(request)
            effort = request.get("reasoning_effort")
        self.requests.append(
            {
                "path": path,
                "authorization": http.headers.get("Authorization"),
                "api_key": http.headers.get("api-key"),
                "tools": turn.tools,
                "reasoning_effort": effort,
                "stream": bool(request.get("stream")),
                "body": body,
                "turn": turn,
            }
        )
        sent = {http.headers.get("Authorization"), http.headers.get("api-key")}
        if self.key and not sent & {f"Bearer {self.key}", self.key}:
            error = {"message": "Incorrect API key provided", "code": "invalid_api_key"}
            return _json(http, 401, {"error": error})
        if self.limited:
            wait = self.limited.pop(0)
            error = {"message": "exceeded token rate limit", "code": "rate_limit_exceeded"}
            return _json(http, 429, {"error": error}, {"Retry-After": wait} if wait else {})
        if not responses and "/chat/completions" not in path:
            return _json(http, 404, {"error": {"message": "unknown path"}})
        if message := self.refusal(effort, turn.tools):
            param = "reasoning.effort" if responses else "reasoning_effort"
            error = {"message": message, "type": "invalid_request_error", "param": param}
            return _json(http, 400, {"error": error})
        step = self.policy(turn)
        usage_in = len(body) // 4
        if responses:
            return _json(http, 200, _response(request["model"], step, usage_in))
        if request.get("stream"):
            include_usage = (request.get("stream_options") or {}).get("include_usage")
            return _stream(http, request["model"], step, usage_in if include_usage else None)
        return _json(http, 200, _completion(request["model"], step, usage_in))

    def refusal(self, effort: str | None, tools: list[str]) -> str | None:
        if self.reject == "needs-none":
            if tools and effort != "none":
                return "Function tools need reasoning_effort set to 'none' for this model."
            return None
        if effort is None or self.reject == "off":
            return None
        if self.reject == "param":
            return "Unsupported parameter: reasoning_effort"
        if self.reject == "tools" and effort == "none":
            return None
        if tools:
            return "Function tools with reasoning_effort are not supported for this model."
        return None

    def __enter__(self) -> FakeLLM:
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *args: Any) -> None:
        self.server.shutdown()
        self.server.server_close()


# -- wire formats ---------------------------------------------------------------------------


def _json(
    http: Any, status: int, payload: dict[str, Any], headers: dict[str, str] | None = None
) -> None:
    data = json.dumps(payload).encode()
    http.send_response(status)
    http.send_header("Content-Type", "application/json")
    http.send_header("Content-Length", str(len(data)))
    for name, value in (headers or {}).items():
        http.send_header(name, value)
    http.end_headers()
    http.wfile.write(data)


_IDS = itertools.count(1)


def _call_id() -> str:
    return f"call_{next(_IDS)}"


def _completion(model: str, step: Step | str, usage_in: int) -> dict[str, Any]:
    message: dict[str, Any] = {"role": "assistant", "content": None}
    if step == NO_CHOICES:
        pass
    elif isinstance(step, str):
        message["content"] = step
    else:
        message["content"] = step[2] if len(step) > 2 else None
        function = {"name": step[0], "arguments": json.dumps(step[1])}
        message["tool_calls"] = [{"id": _call_id(), "type": "function", "function": function}]
    finish = "stop" if isinstance(step, str) else "tool_calls"
    return {
        "id": "chatcmpl-fake",
        "object": "chat.completion",
        "created": 0,
        "model": model,
        "choices": []
        if step == NO_CHOICES
        else [{"index": 0, "message": message, "finish_reason": finish}],
        "usage": {
            "prompt_tokens": usage_in,
            "completion_tokens": OUTPUT_TOKENS,
            "total_tokens": usage_in + OUTPUT_TOKENS,
        },
    }


def _stream(http: Any, model: str, step: Step | str, usage_in: int | None) -> None:
    http.send_response(200)
    http.send_header("Content-Type", "text/event-stream")
    http.end_headers()

    def send(delta: dict[str, Any] | None, finish: str | None = None, **extra: Any) -> None:
        choices = [] if delta is None else [{"index": 0, "delta": delta, "finish_reason": finish}]
        chunk = {
            "id": "chatcmpl-fake",
            "object": "chat.completion.chunk",
            "created": 0,
            "model": model,
            "choices": choices,
            **extra,
        }
        http.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
        http.wfile.flush()

    if isinstance(step, str):
        send({"role": "assistant", "content": ""})
        for word in step.split(" "):
            send({"content": word + " "})
        send({}, "stop")
    else:
        if len(step) > 2:
            send({"role": "assistant", "content": step[2]})
        arguments = json.dumps(step[1])
        half = len(arguments) // 2
        head = {"name": step[0], "arguments": arguments[:half]}
        call = {"index": 0, "id": _call_id(), "type": "function", "function": head}
        send({"role": "assistant", "tool_calls": [call]})
        send({"tool_calls": [{"index": 0, "function": {"arguments": arguments[half:]}}]})
        send({}, "tool_calls")
    if usage_in is not None:
        usage = {
            "prompt_tokens": usage_in,
            "completion_tokens": OUTPUT_TOKENS,
            "total_tokens": usage_in + OUTPUT_TOKENS,
        }
        send(None, usage=usage)
    http.wfile.write(b"data: [DONE]\n\n")


def _response(model: str, step: Step | str, usage_in: int) -> dict[str, Any]:
    if isinstance(step, str):
        content = [{"type": "output_text", "text": step, "annotations": []}]
        item: dict[str, Any] = {
            "type": "message",
            "id": "msg_fake",
            "role": "assistant",
            "status": "completed",
            "content": content,
        }
    else:
        item = {
            "type": "function_call",
            "id": "fc_fake",
            "call_id": _call_id(),
            "name": step[0],
            "arguments": json.dumps(step[1]),
            "status": "completed",
        }
    return {
        "id": "resp_fake",
        "object": "response",
        "created_at": 0,
        "model": model,
        "status": "completed",
        "output": [item],
        "parallel_tool_calls": True,
        "tool_choice": "auto",
        "tools": [],
        "usage": {
            "input_tokens": usage_in,
            "output_tokens": OUTPUT_TOKENS,
            "total_tokens": usage_in + OUTPUT_TOKENS,
            "input_tokens_details": {"cached_tokens": 0},
            "output_tokens_details": {"reasoning_tokens": 0},
        },
    }
