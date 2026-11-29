"""Local OpenAI-compatible stub (stdlib): SSE streaming, scripted tool calls, reasoning 400s.

It is not a model. It walks a fixed script: load_capability (the skill, when offered), kb_status,
plan_create, plan_add_ops, plan_preview, plan_apply, then a short final text. The next step follows from the tool results it was sent.

``reject`` policy: ``off``; ``param`` (400 while reasoning_effort is present); ``tools`` (400
while tools come with an effort other than "none"); ``always-tools`` (``tools``, and "none" is
refused too, so the client has to omit the parameter); ``needs-none`` (400 while tools come
without ``reasoning_effort="none"``, also when none was sent: a model that reasons by default).
"""

import argparse
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

PLAN_FIXTURE = Path(__file__).resolve().parent.parent / "mcp-sdk-v2" / "fixtures" / "plan.json"
FINAL_TEXT = "The plan was handled. This text arrives in several streamed chunks."


def _sample_op() -> dict[str, Any]:
    op = json.loads(PLAN_FIXTURE.read_text(encoding="utf-8"))["ops"][0]
    keys = ("op", "path", "dest_dir", "new_name", "reason")
    return {k: op[k] for k in keys if op.get(k)}


def next_step(
    messages: list[dict[str, Any]], tools: list[str]
) -> tuple[str, dict[str, Any]] | None:
    """The tool call to make now, or None for the final text."""
    names = {c["id"]: c["function"]["name"] for m in messages for c in m.get("tool_calls") or []}
    results = {names.get(m["tool_call_id"]): m["content"] for m in messages if m["role"] == "tool"}
    if "load_capability" in tools and "load_capability" not in results:
        return "load_capability", {"id": "tct-poc-plan"}
    if "kb_status" not in results:
        return "kb_status", {}
    if "plan_create" not in results:
        return "plan_create", {}
    plan_id = json.loads(results["plan_create"])["plan_id"]
    if "plan_add_ops" not in results:
        return "plan_add_ops", {"plan_id": plan_id, "ops": [_sample_op()]}
    if "plan_preview" not in results:
        return "plan_preview", {"plan_id": plan_id}
    if "plan_apply" not in results:
        return "plan_apply", {"plan_id": plan_id}
    return None


class StubLLM:
    def __init__(self, reject: str = "off", port: int = 0) -> None:
        self.reject = reject
        self.requests: list[dict[str, Any]] = []
        stub = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:
                pass

            def _json(self, status: int, payload: dict[str, Any]) -> None:
                body = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self) -> None:
                request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                tools = [t["function"]["name"] for t in request.get("tools") or []]
                effort = request.get("reasoning_effort")
                stub.requests.append(
                    {
                        "path": self.path,
                        "authorization": self.headers.get("Authorization"),
                        "api_key": self.headers.get("api-key"),
                        "tools": tools,
                        "reasoning_effort": effort,
                        "stream": bool(request.get("stream")),
                        "messages": request["messages"],
                    }
                )
                if "/chat/completions" not in self.path:
                    self._json(404, {"error": {"message": "unknown path"}})
                    return
                if message := stub.refusal(effort, tools):
                    error = {"message": message, "type": "invalid_request_error"}
                    self._json(400, {"error": error | {"param": "reasoning_effort"}})
                    return
                step = next_step(request["messages"], tools) if tools else None
                if request.get("stream"):
                    self._stream(request["model"], step)
                else:
                    self._complete(request["model"], step)

            def _call(self, step: tuple[str, dict[str, Any]]) -> dict[str, Any]:
                call_id = f"call_{len(stub.requests)}"
                function = {"name": step[0], "arguments": json.dumps(step[1])}
                return {"id": call_id, "type": "function", "function": function}

            def _complete(self, model: str, step: Any) -> None:
                message: dict[str, Any] = {"role": "assistant", "content": None}
                if step:
                    message["tool_calls"] = [self._call(step)]
                else:
                    message["content"] = FINAL_TEXT
                self._json(
                    200,
                    {
                        "id": "chatcmpl-stub",
                        "object": "chat.completion",
                        "created": 0,
                        "model": model,
                        "choices": [
                            {
                                "index": 0,
                                "message": message,
                                "finish_reason": "tool_calls" if step else "stop",
                            }
                        ],
                    },
                )

            def _stream(self, model: str, step: Any) -> None:
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()

                def send(delta: dict[str, Any], finish: str | None = None) -> None:
                    chunk = {
                        "id": "chatcmpl-stub",
                        "object": "chat.completion.chunk",
                        "created": 0,
                        "model": model,
                        "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
                    }
                    self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
                    self.wfile.flush()

                if step:
                    call = self._call(step)
                    arguments = call["function"]["arguments"]
                    half = len(arguments) // 2
                    head = {"name": step[0], "arguments": arguments[:half]}
                    send(
                        {
                            "role": "assistant",
                            "tool_calls": [{**call, "index": 0, "function": head}],
                        }
                    )
                    tail = {"arguments": arguments[half:]}
                    send({"tool_calls": [{"index": 0, "function": tail}]})
                    send({}, "tool_calls")
                else:
                    send({"role": "assistant", "content": ""})
                    for word in FINAL_TEXT.split(" "):
                        send({"content": word + " "})
                    send({}, "stop")
                self.wfile.write(b"data: [DONE]\n\n")

        self.server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"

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

    def __enter__(self) -> "StubLLM":
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *args: Any) -> None:
        self.server.shutdown()
        self.server.server_close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8799)
    parser.add_argument(
        "--reject", choices=["off", "param", "tools", "always-tools", "needs-none"], default="off"
    )
    args = parser.parse_args()
    stub = StubLLM(args.reject, args.port)
    print(f"stub LLM on {stub.url}/v1")
    stub.server.serve_forever()


if __name__ == "__main__":
    main()
