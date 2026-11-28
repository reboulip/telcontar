"""Wire format: newline-delimited JSON-RPC 2.0 (UTF-8), one object per line."""

from __future__ import annotations

import json
from typing import Any

PROTOCOL = 1
VERSION = "0.0.0-poc6"
MAX_LINE = 16 * 1024 * 1024

# Stable codes from docs/developer/v2/specs/mcp-surface.md.
ERROR_CODES = (
    "kb_not_found",
    "path_outside_base",
    "profile_validation",
    "plan_not_approved",
    "approval_required",
    "budget_exceeded",
    "egress_blocked",
    "job_running",
    "not_supported",
)


class RpcError(Exception):
    """A structured error; travels as JSON-RPC error -32000 with data {code, hint}."""

    def __init__(self, code: str, message: str, hint: str = "") -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.hint = hint

    def to_wire(self) -> dict[str, Any]:
        data = {"code": self.code, "hint": self.hint}
        return {"code": -32000, "message": self.message, "data": data}

    @classmethod
    def from_wire(cls, error: dict[str, Any]) -> RpcError:
        data = error.get("data") or {}
        code = data.get("code", str(error.get("code")))
        return cls(code, error.get("message", ""), data.get("hint", ""))


def encode(message: dict[str, Any]) -> bytes:
    line = json.dumps(message, ensure_ascii=False, separators=(",", ":")).encode() + b"\n"
    if len(line) > MAX_LINE:
        raise RpcError("not_supported", "message larger than 16 MiB", "page the request")
    return line


def decode(line: bytes) -> dict[str, Any]:
    message = json.loads(line)
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
        raise ValueError("not a JSON-RPC 2.0 object")
    return message
