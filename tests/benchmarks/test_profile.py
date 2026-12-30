"""Where the tokens of a session went (benchmarks/profile.py)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from benchmarks.profile import session


def _turn(ident: str, context: int, name: str, given: dict[str, Any]) -> dict[str, Any]:
    use = {"input_tokens": context, "cache_read_input_tokens": 0}
    block = {"type": "tool_use", "id": f"call-{ident}", "name": name, "input": given}
    return {"type": "assistant", "message": {"id": ident, "usage": use, "content": [block]}}


def _result(ident: str, text: str) -> dict[str, Any]:
    block = {"type": "tool_result", "tool_use_id": f"call-{ident}", "content": text}
    return {"type": "user", "message": {"content": [block]}}


def test_a_result_is_paid_again_on_each_turn_that_follows(tmp_path: Path) -> None:
    events = [
        _turn("1", 1000, "mcp__telcontar__search", {"query": "x"}),
        _result("1", "a" * 9000 + " paie.docx"),
        _turn("2", 4000, "Bash", {"command": "find . -name x"}),
        _result("2", "nothing"),
        _turn("3", 4000, "Bash", {"command": "date"}),
    ]
    path = tmp_path / "one.jsonl"
    path.write_text("\n".join(json.dumps(event) for event in events))
    found = session(path, {"paie.docx"})
    assert (found["turns"], found["start"], found["end"], found["found_at"]) == (3, 1000, 4000, 1)
    assert found["calls"] == {"tct search": 1, "sweep": 1, "Bash": 1}
    assert found["carried"]["start"] == 3000
    assert 5500 < found["carried"]["tct search"] <= 6000  # its 3,000 tokens, on two turns
