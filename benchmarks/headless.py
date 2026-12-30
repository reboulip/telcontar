"""Run one Claude Code session from a script and measure it (BL7, BL49).

The session sees only what the benchmark gives it: no user settings, no connector, no hook. Its first
event lists the servers it really has, and a session with another one is refused. ``claude`` uses the
login of the person who runs the benchmark, so each session counts on their plan.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import telcontar

PACKAGE = Path(telcontar.__file__).resolve().parent
READ_TOOLS = ["Read", "Glob", "Grep", "Bash", "ToolSearch", "Skill"]
"""What a user has. Without ``ToolSearch`` Claude Code loads every MCP tool at the start, 22,000 tokens
more on each turn; without ``Skill`` no session can read how to use telcontar (2026-12-29)."""
ANSWERS = ("ground_truth", "corpusgen", "tests/fixtures")
"""Where the answers are. A session has a shell, so it could find them."""
TOKENS = {
    "fresh": "input_tokens",
    "cache_write": "cache_creation_input_tokens",
    "cache_read": "cache_read_input_tokens",
    "output": "output_tokens",
}

LIMITS = {"error_max_turns": "turns", "error_max_budget_usd": "budget"}


class NotMeasured(RuntimeError):
    """The session says nothing about the product: plan limit, network, wrong setup. Do not score it."""

    spent: Session | None = None
    """What it used before it stopped: the plan has paid for it."""


@dataclass
class Session:
    text: str = ""
    model: str = ""
    version: str = ""
    tokens: dict[str, int] = field(default_factory=dict)
    cost_usd: float = 0.0
    """What the API would bill. A plan does not bill it."""
    seconds: float = 0.0
    turns: int = 0
    calls: list[str] = field(default_factory=list)
    failed: str | None = None
    """``timeout``, ``turns`` or ``budget``: the session worked but did not finish, which is a result."""

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def parse(lines: list[str], servers: set[str]) -> Session:
    """Read a ``stream-json`` transcript. Raises ``NotMeasured`` when it cannot count."""
    session, seen_end = Session(), False
    for line in lines:
        if not line.startswith("{"):
            continue
        event = json.loads(line)
        kind = event.get("type")
        if kind == "system" and event.get("subtype") == "init":
            found = {s["name"]: s["status"] for s in event["mcp_servers"]}
            if set(found) != servers or set(found.values()) - {"connected"}:
                raise NotMeasured(f"expected the servers {sorted(servers)}, got {found}")
            session.model, session.version = event["model"], event["claude_code_version"]
        elif kind == "assistant":
            for block in event["message"]["content"]:
                if block["type"] == "tool_use":
                    session.calls.append(block["name"])
                    if any(word in json.dumps(block.get("input")) for word in ANSWERS):
                        raise NotMeasured("the session looked at the ground truth")
        elif kind == "result":
            seen_end = True
            session.text = event.get("result") or ""
            # A session has one result more when a background task ends: the cost is a running total,
            # the tokens and the turns are not.
            for name, key in TOKENS.items():
                session.tokens[name] = session.tokens.get(name, 0) + event["usage"].get(key, 0)
            session.cost_usd = event["total_cost_usd"]
            session.turns += event["num_turns"]
            if event["subtype"] in LIMITS:
                session.failed = LIMITS[event["subtype"]]
            elif event["is_error"]:
                stopped = NotMeasured(session.text[:300] or event["subtype"])
                stopped.spent = session
                raise stopped
    if not session.model:
        raise NotMeasured("the session did not start")
    if not seen_end:
        session.failed = "timeout"
    return session


def strays(lines: list[str], before: set[Path], shared: Path) -> list[Path]:
    """What a session wrote in ``shared`` under a name it chose (``/tmp/x.py``): ``TMPDIR`` does not
    stop that. Only what is new and named by the session: another program may write there too."""
    said = "\n".join(lines)
    names = {
        n.replace("$$", "\0") for n in re.findall(re.escape(str(shared)) + r"/([\w.$-]+)", said)
    }
    named = [re.compile(re.escape(n).replace("\0", r"\d+")) for n in names]
    new = set(shared.iterdir()) - before
    return sorted(p for p in new if any(n.fullmatch(p.name) for n in named))


def run(
    prompt: str,
    cwd: Path,
    *,
    model: str,
    home: Path | None = None,
    max_turns: int = 40,
    timeout: float = 600,
    budget: float | None = None,
    claude: str = "claude",
    transcript: Path | None = None,
) -> Session:
    """One session in ``cwd``. ``home`` (a ``TCT_HOME``) gives it telcontar: the server and the skills.
    ``budget``: the dollars at API prices after which the session is stopped.
    ``transcript``: where to keep all it said and read, to see later where the tokens went."""
    servers: dict[str, Any] = {}
    command = [claude, "-p", "--model", model, "--output-format", "stream-json", "--verbose"]
    command += ["--no-session-persistence", "--setting-sources", "project", "--strict-mcp-config"]
    command += ["--max-turns", str(max_turns), "--tools", ",".join(READ_TOOLS)]
    if budget is not None:
        command += ["--max-budget-usd", str(budget)]
    allowed = list(READ_TOOLS)
    if home is not None:
        env = {"TCT_HOME": str(home), "PYTHONPATH": str(PACKAGE.parent)}
        servers["telcontar"] = {
            "command": sys.executable,
            "args": ["-m", "telcontar", "mcp"],
            "env": env,
        }
        command += ["--plugin-dir", str(PACKAGE / "plugin")]
        allowed.append("mcp__telcontar")
    command += ["--mcp-config", json.dumps({"mcpServers": servers})]
    command += ["--allowedTools", ",".join(allowed)]
    # The parent session must not leak into the child, and both sides get the same Python (docx, xlsx).
    env = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE") or k == CONFIG}
    env["PATH"] = os.pathsep.join([str(Path(sys.executable).parent), env.get("PATH", "")])
    with (
        tempfile.TemporaryFile("w+", encoding="utf-8") as out,
        tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as own,
    ):
        # A slow command that goes on in the background is waited for after the answer: 5 minutes more.
        env["CLAUDE_CODE_DISABLE_BACKGROUND_TASKS"] = "1"
        env["TMPDIR"] = own  # what one session writes must not help the next one
        shared = Path(tempfile.gettempdir())
        before = set(shared.iterdir())
        started = time.monotonic()
        process = subprocess.Popen(
            command, cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=out, stderr=subprocess.STDOUT
        )
        try:
            process.communicate(prompt.encode(), timeout=timeout)
        except subprocess.TimeoutExpired:
            process.terminate()
            process.wait(30)
        seconds = time.monotonic() - started
        out.seek(0)
        lines = out.read().splitlines()
    for path in strays(lines, before, shared):
        shutil.rmtree(path, ignore_errors=True) if path.is_dir() else path.unlink(missing_ok=True)
    if transcript is not None:
        transcript.parent.mkdir(parents=True, exist_ok=True)
        transcript.write_text("\n".join(lines), encoding="utf-8")
    try:
        session = parse(lines, set(servers))
    except NotMeasured as exc:
        again = NotMeasured(f"{exc} | {' '.join(lines[-1:])[:300]}")
        if exc.spent:
            again.spent = exc.spent
            again.spent.seconds = round(seconds, 1)
        raise again from None
    session.seconds = round(seconds, 1)
    return session


CONFIG = "CLAUDE_CONFIG_DIR"  # where the login of Claude Code is
