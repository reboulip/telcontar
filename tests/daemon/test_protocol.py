"""The wire format: lines, size cap and errors."""

from __future__ import annotations

import pytest

from telcontar.core.errors import ErrorCode, TctError
from telcontar.daemon import protocol


def test_a_message_is_one_utf8_line() -> None:
    line = protocol.encode({"jsonrpc": "2.0", "id": 1, "method": "x", "params": {"t": "é\n"}})
    assert line.endswith(b"\n")
    assert line.count(b"\n") == 1  # a newline inside a string is escaped
    assert protocol.decode(line)["params"] == {"t": "é\n"}


@pytest.mark.parametrize("line", [b"[]", b'{"id": 1}', b'{"jsonrpc": "1.0"}', b"not json"])
def test_decode_refuses_what_is_not_json_rpc_2(line: bytes) -> None:
    with pytest.raises(ValueError):
        protocol.decode(line)


def test_a_message_over_16_mib_is_refused_with_a_code() -> None:
    big = {"jsonrpc": "2.0", "id": 1, "result": {"text": "x" * protocol.MAX_LINE}}
    with pytest.raises(TctError) as caught:
        protocol.encode(big)
    assert caught.value.code == ErrorCode.not_supported


def test_an_error_crosses_the_wire_with_its_code_hint_and_data() -> None:
    error = TctError(ErrorCode.job_running, "busy", "wait", {"job_id": "J1"})
    wire = protocol.error_to_wire(error)
    assert wire["code"] == protocol.RPC_ERROR
    rebuilt = protocol.error_from_wire(wire)
    assert (rebuilt.code, rebuilt.message, rebuilt.hint, rebuilt.data) == (
        "job_running",
        "busy",
        "wait",
        {"job_id": "J1"},
    )


def test_an_error_without_data_becomes_internal() -> None:
    rebuilt = protocol.error_from_wire({"code": -32603, "message": "boom"})
    assert rebuilt.code == ErrorCode.internal
    assert rebuilt.message == "boom"
