"""The transcript of a Claude Code session: what is counted, and what is refused. No model runs."""

from __future__ import annotations

import json
import os
import stat
import sys
from pathlib import Path
from typing import Any

import pytest

from benchmarks import headless


def lines(
    servers: dict[str, str], subtype: str = "success", is_error: bool = False, end: bool = True
) -> list[str]:
    named = [{"name": name, "status": status} for name, status in servers.items()]
    events: list[dict[str, Any]] = [
        {
            "type": "system",
            "subtype": "init",
            "mcp_servers": named,
            "model": "m-1",
            "claude_code_version": "2",
        },
        {
            "type": "assistant",
            "message": {
                "content": [{"type": "text", "text": "x"}, {"type": "tool_use", "name": "Read"}]
            },
        },
    ]
    if end:
        usage = {
            "input_tokens": 1,
            "cache_creation_input_tokens": 2,
            "cache_read_input_tokens": 3,
            "output_tokens": 4,
        }
        events.append(
            {
                "type": "result",
                "subtype": subtype,
                "is_error": is_error,
                "result": "done",
                "usage": usage,
                "total_cost_usd": 0.5,
                "num_turns": 2,
            }
        )
    return ["a warning that is not JSON", *map(json.dumps, events)]


def test_tokens_turns_and_calls_come_from_the_transcript() -> None:
    session = headless.parse(lines({"telcontar": "connected"}), {"telcontar"})
    assert session.tokens == {"fresh": 1, "cache_write": 2, "cache_read": 3, "output": 4}
    assert (session.text, session.turns, session.calls) == ("done", 2, ["Read"])
    assert (session.model, session.cost_usd, session.failed) == ("m-1", 0.5, None)


@pytest.mark.parametrize(
    "servers", [{}, {"telcontar": "failed"}, {"telcontar": "connected", "bank": "connected"}]
)
def test_a_session_with_other_servers_is_not_counted(servers: dict[str, str]) -> None:
    with pytest.raises(headless.NotMeasured, match="expected the servers"):
        headless.parse(lines(servers), {"telcontar"})


def test_a_session_that_looks_at_the_answers_is_not_counted() -> None:
    found = lines({})
    found[2] = found[2].replace(
        '"name": "Read"', '"name": "Read", "input": {"p": "/x/ground_truth.json"}'
    )
    with pytest.raises(headless.NotMeasured, match="ground truth"):
        headless.parse(found, set())


def test_an_unfinished_session_is_a_result_but_an_error_is_not() -> None:
    assert headless.parse(lines({}, "error_max_turns", True), set()).failed == "turns"
    assert headless.parse(lines({}, "error_max_budget_usd", True), set()).failed == "budget"
    assert headless.parse(lines({}, end=False), set()).failed == "timeout"
    with pytest.raises(headless.NotMeasured, match="done") as stopped:  # a plan limit, the network
        headless.parse(lines({}, is_error=True), set())
    assert stopped.value.spent and stopped.value.spent.cost_usd == 0.5  # the plan has paid for it
    with pytest.raises(headless.NotMeasured, match="did not start"):
        headless.parse(["Invalid API key"], set())


@pytest.mark.skipif(sys.platform == "win32", reason="the stub is a script with a shebang")
def test_the_child_gets_its_own_setup_and_no_variable_of_the_parent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stub, seen = tmp_path / "claude", tmp_path / "seen.json"
    answer = "\n".join(lines({"telcontar": "connected"}))
    stub.write_text(
        f"#!{sys.executable}\nimport json, os, sys\n"
        f"open({str(seen)!r}, 'w').write(json.dumps([sys.argv, dict(os.environ), sys.stdin.read()]))\n"
        f"print({answer!r})\n"
    )
    stub.chmod(stub.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("CLAUDECODE", "1")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", "/login")
    home = tmp_path / "home"
    session = headless.run("A question", tmp_path, model="m", home=home, claude=str(stub))
    argv, env, prompt = json.loads(seen.read_text())
    assert session.text == "done" and prompt == "A question"
    assert "CLAUDECODE" not in env and env["CLAUDE_CONFIG_DIR"] == "/login"
    assert env["PATH"].split(os.pathsep)[0] == str(Path(sys.executable).parent)
    assert "--strict-mcp-config" in argv and argv[argv.index("--setting-sources") + 1] == "project"
    config = json.loads(argv[argv.index("--mcp-config") + 1])["mcpServers"]
    assert config["telcontar"]["env"]["TCT_HOME"] == str(home)


def test_a_session_that_ends_in_two_parts_counts_both() -> None:
    whole = lines({})
    one, two = headless.parse(whole, set()), headless.parse([*whole, whole[-1]], set())
    assert (two.turns, two.tokens["output"]) == (2 * one.turns, 2 * one.tokens["output"])
    assert two.cost_usd == one.cost_usd  # a running total
