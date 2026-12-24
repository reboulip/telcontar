"""Wire format: newline-delimited JSON-RPC 2.0 (UTF-8), one object per line.

Request: ``{"jsonrpc":"2.0","id":int,"method":str,"params":{...}}``. ``params`` is always an object.
Success: ``result`` is the core result dict. Failure: ``error = {"code": -32000, "message": m,
"data": TctError.to_dict()}``. Events: notifications ``{"method": "event", "params": {...}}``.

Bump ``PROTOCOL`` when a method's params or result change in an incompatible way. A daemon refuses
an older client, and drains for a newer one (see ``server.Daemon.hello``).
"""

from __future__ import annotations

import json
from typing import Any

import telcontar
from telcontar.core.errors import ErrorCode, TctError

PROTOCOL = 1
VERSION = telcontar.__version__
MAX_LINE = 16 * 1024 * 1024
RPC_ERROR = -32000
INTERNAL_ERROR = -32603


def encode(message: dict[str, Any]) -> bytes:
    line = json.dumps(message, ensure_ascii=False, separators=(",", ":")).encode() + b"\n"
    if len(line) > MAX_LINE:
        raise TctError(
            ErrorCode.not_supported, "a message is larger than 16 MiB", "Ask for a smaller page."
        )
    return line


def decode(line: bytes) -> dict[str, Any]:
    """Parse one line. Raise ``ValueError`` when it is not a JSON-RPC 2.0 object."""
    message = json.loads(line)
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
        raise ValueError("not a JSON-RPC 2.0 object")
    return message


def error_to_wire(error: TctError) -> dict[str, Any]:
    return {"code": RPC_ERROR, "message": error.message, "data": error.to_dict()}


def error_from_wire(wire: dict[str, Any]) -> TctError:
    data = wire.get("data")
    if isinstance(data, dict) and "code" in data:
        return TctError.from_dict(data)
    return TctError(ErrorCode.internal, str(wire.get("message") or "the daemon failed"))
