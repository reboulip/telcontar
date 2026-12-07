"""The six runtimes ``tct install`` can configure, and where each keeps its MCP server entry.

**Formats verified by reading the vendors' documentation on 2026-12-07 (web search; no runtime
was run).** Treat each as a claim that the first real install on that runtime has to confirm (the
Gate G2 checklist lists them):

- Claude Code: user scope ``~/.claude.json``, top-level ``mcpServers``; entry ``type stdio``,
  ``command``, ``args``. Skills: ``~/.claude/skills/<name>/SKILL.md``. Running Claude Code rewrites
  ``~/.claude.json``: install while it is closed, or run it again afterwards.
- Claude Desktop: ``claude_desktop_config.json`` (macOS ``~/Library/Application Support/Claude``,
  Windows ``%APPDATA%\\Claude``, Linux ``~/.config/Claude``, the last one not documented), top-level
  ``mcpServers`` with ``command`` and ``args``. A Microsoft Store install may read a virtualised
  copy of the Windows file. No skills: Desktop takes them from the plugin or an upload.
- opencode: ``~/.config/opencode/opencode.json``, ``mcp`` object, entry ``type local``, ``command``
  as an array, ``enabled``. The v2 docs name a ``mcp.servers`` table instead: the v1 shape is used
  until a v2 release is seen in the field. Skills: ``~/.config/opencode/skills/<name>/SKILL.md``.
- VS Code: user ``mcp.json`` (``Code/User/mcp.json``), top-level ``servers``, entry ``type stdio``.
  The file may hold comments (JSONC): then nothing is written and the entry is shown to paste. VS
  Code's newer docs prefer ``mcpServers`` in a portable file; recheck. No skills exported.
- Hermes Agent: ``~/.hermes/config.yaml``, ``mcp_servers`` mapping with ``command`` and ``args``;
  skills in ``~/.hermes/skills/<name>/SKILL.md``. YAML is edited as text (no YAML library): a
  marked block is appended when the file has no ``mcp_servers`` key; otherwise the entry is shown.
- Mistral Vibe: ``~/.vibe/config.toml``, array of tables ``[[mcp_servers]]`` with ``name``,
  ``transport = "stdio"``, ``command``, ``args``. The skills folder is not documented: nothing
  exported. Mistral Vibe Work is not reachable (remote MCP only).
"""

from __future__ import annotations

import os
import shutil
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from telcontar.core.home import user_home

SERVER_NAME = "telcontar"
Format = Literal["json", "toml_vibe", "yaml_hermes"]


@dataclass(frozen=True)
class InstallEnv:
    """The places a runtime keeps its files. Tests build one over a temporary folder."""

    home: Path
    platform: str
    appdata: Path | None = None
    xdg_config: Path | None = None

    @classmethod
    def from_os(cls) -> InstallEnv:
        appdata, xdg = os.environ.get("APPDATA"), os.environ.get("XDG_CONFIG_HOME")
        return cls(
            user_home(),
            sys.platform,
            Path(appdata) if appdata else None,
            Path(xdg) if xdg else None,
        )

    @property
    def config_home(self) -> Path:
        return self.xdg_config or self.home / ".config"

    @property
    def app_support(self) -> Path:
        if self.platform == "win32":
            return self.appdata or self.home / "AppData" / "Roaming"
        if self.platform == "darwin":
            return self.home / "Library" / "Application Support"
        return self.config_home


@dataclass(frozen=True)
class Runtime:
    id: str
    label: str
    fmt: Format
    config: Callable[[InstallEnv], Path]
    detect: Callable[[InstallEnv], Path]
    """A path whose existence, or a program on PATH named ``program``, shows the runtime is there."""
    program: str | None = None
    container: tuple[str, ...] = ()
    """JSON only: the keys to the object that holds the servers."""
    entry: Callable[[str], dict[str, Any]] | None = None
    skills: Callable[[InstallEnv], Path] | None = None
    deny: tuple[str, ...] = ()
    deny_where: str = ""

    def detected(self, env: InstallEnv) -> bool:
        return self.detect(env).exists() or (
            self.program is not None and shutil.which(self.program) is not None
        )


def _stdio(command: str) -> dict[str, Any]:
    return {"type": "stdio", "command": command, "args": ["mcp"]}


def _plain(command: str) -> dict[str, Any]:
    return {"command": command, "args": ["mcp"]}


def _opencode(command: str) -> dict[str, Any]:
    return {"type": "local", "command": [command, "mcp"], "enabled": True}


DENY_SHELL = ("rm", "rmdir", "del", "erase", "Remove-Item", "shred")

RUNTIMES: dict[str, Runtime] = {
    "claude-code": Runtime(
        "claude-code",
        "Claude Code",
        "json",
        config=lambda e: e.home / ".claude.json",
        detect=lambda e: e.home / ".claude",
        program="claude",
        container=("mcpServers",),
        entry=_stdio,
        skills=lambda e: e.home / ".claude" / "skills",
        deny=tuple(f"Bash({name}:*)" for name in DENY_SHELL),
        deny_where='"permissions": {"deny": [...]} in ~/.claude/settings.json',
    ),
    "claude-desktop": Runtime(
        "claude-desktop",
        "Claude Desktop",
        "json",
        config=lambda e: e.app_support / "Claude" / "claude_desktop_config.json",
        detect=lambda e: e.app_support / "Claude",
        container=("mcpServers",),
        entry=_plain,
    ),
    "opencode": Runtime(
        "opencode",
        "opencode",
        "json",
        config=lambda e: e.config_home / "opencode" / "opencode.json",
        detect=lambda e: e.config_home / "opencode",
        program="opencode",
        container=("mcp",),
        entry=_opencode,
        skills=lambda e: e.config_home / "opencode" / "skills",
        deny=tuple(f"{name} *" for name in DENY_SHELL),
        deny_where='"permission": {"bash": {"<pattern>": "deny"}} in opencode.json',
    ),
    "vscode": Runtime(
        "vscode",
        "VS Code",
        "json",
        config=lambda e: e.app_support / "Code" / "User" / "mcp.json",
        detect=lambda e: e.app_support / "Code" / "User",
        program="code",
        container=("servers",),
        entry=_stdio,
    ),
    "hermes": Runtime(
        "hermes",
        "Hermes Agent",
        "yaml_hermes",
        config=lambda e: e.home / ".hermes" / "config.yaml",
        detect=lambda e: e.home / ".hermes",
        skills=lambda e: e.home / ".hermes" / "skills",
    ),
    "vibe": Runtime(
        "vibe",
        "Mistral Vibe",
        "toml_vibe",
        config=lambda e: e.home / ".vibe" / "config.toml",
        detect=lambda e: e.home / ".vibe",
    ),
}
